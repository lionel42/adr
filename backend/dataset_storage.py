import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from enum import Enum
from typing import NamedTuple

import numpy as np
import pandas as pd

from sqlalchemy import (
    BigInteger,
    Column,
    Computed,
    DateTime,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    and_,
    bindparam,
    column,
    func,
    inspect,
    or_,
    text,
)
from sqlalchemy import table as sa_table
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.sql import TableClause
from sqlmodel import Session, delete, select

from avoca.bindings.ebas_flags import QA_Flag, flags_to_ebas, ebas_flag_to_avoca

from .models import (
    Dataset,
    DatasetMetadata,
    DatasetPerson,
    DatasetSubstanceLink,
    DatasetVariable,
    QA_FIELD_KEYS,
    SUBSTANCES_MAX_LEN,
    QaBlock,
    StationMetadata,
    Substance,
)
from .nas_metadata import QaBlockValues

# Delimiter used to flatten avoca's MultiIndex columns (substance, field) into a
# single MySQL column name, e.g. ("Ethane", "conc") -> "Ethane.conc".
COLUMN_LEVEL_SEP = "."
# Top-level MultiIndex label avoca uses for non-substance columns (e.g. timestamps).
NON_SUBSTANCE_LEVEL = "-"
# Longest column name MySQL accepts
COLUMN_NAME_MAX_LEN = 64

logger = logging.getLogger(__name__)

DATETIME_START_COL = "dt_start"
DATETIME_END_COL = "dt_end"


# Characters of a comment: in UTF-8 at most 4 bytes each, so within the 65535
# bytes of a MySQL TEXT column
COMMENT_MAX_LENGTH = 10_000


class DataType(Enum):
    DATASET = "dataset"
    FLAG = "flags"
    COMMENT = "comments"


def quote_identifier(db: Session, name: str) -> str:
    """Quote a table/column name for raw SQL, escaped for the current database.

    Column names are built from substance names in uploaded files, so they must
    never be pasted into SQL as is (e.g. a name containing a backtick).
    """
    return db.get_bind().dialect.identifier_preparer.quote_identifier(name)


def _flatten_column(col: tuple[str, str]) -> str:
    """Flatten a (substance, field) MultiIndex column into a MySQL column name."""
    top, sub = col
    return sub if top == NON_SUBSTANCE_LEVEL else f"{top}{COLUMN_LEVEL_SEP}{sub}"


def _unflatten_column(name: str) -> tuple[str, str]:
    """Inverse of `_flatten_column`.

    Splits on the last separator: substance names may contain dots (e.g. `PM2.5`),
    field names never do.
    """
    if COLUMN_LEVEL_SEP in name:
        top, sub = name.rsplit(COLUMN_LEVEL_SEP, 1)
        return (top, sub)
    return (NON_SUBSTANCE_LEVEL, name)


def datetime_to_epoch_seconds(dt: datetime) -> int:
    """Convert a datetime to integer epoch seconds, treating naive values as UTC."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp())


def _series_to_epoch_seconds(
    series: pd.Series, what: str = "time", allow_missing: bool = False
) -> pd.Series:
    """Convert a datetime series to integer epoch seconds (UTC), truncated to the
    second. Raises ValueError if a value is missing (it would become a huge
    negative number), unless `allow_missing`: then missing values stay missing
    (<NA>, a nullable integer series)."""
    dt = pd.to_datetime(series, unit="s")
    is_missing = dt.isna().to_numpy()
    missing = np.flatnonzero(is_missing)
    if len(missing) and not allow_missing:
        raise ValueError(
            f"{len(missing)} row(s) have no {what}, the first one is data row "
            f"{missing[0] + 1}"
        )
    if dt.dt.tz is not None:
        dt = dt.dt.tz_convert("UTC").dt.tz_localize(None)
    if not len(missing):
        return dt.astype("datetime64[s]").astype("int64")
    seconds = pd.Series(pd.NA, index=dt.index, dtype="Int64")
    present = ~is_missing
    seconds[present] = dt[present].astype("datetime64[s]").astype("int64")
    return seconds


def _sql_type_for_series(series: pd.Series) -> str:
    """Return a MySQL column type for a data column based on its pandas dtype.

    Numbers are always DOUBLE: a first file with only whole numbers must not make
    an integer column, which MySQL would round the decimals of later files to.
    """
    if pd.api.types.is_bool_dtype(series):
        return "BOOLEAN"
    if pd.api.types.is_numeric_dtype(series):
        return "DOUBLE"
    return "TEXT"


def read_dataset(
    db: Session, dataset: Dataset, for_export: bool = False
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read a full dataset data table back into a DataFrame with MultiIndex columns.

    Returns `(df, df_flags)`: `df_flags` has the same index as `df`, one column per
    substance, each cell the tuple of EBAS flag codes of that point. `df` also has
    the flags as avoca `flag` columns; EBAS flags without avoca equivalent are
    left out there.
    """
    df = pd.read_sql_table(
        table_name=dataset.table_name,
        con=db.connection(),
    )
    # In time order: the table has no order (re-imported rows may come last)
    df = df.sort_values(DATETIME_START_COL, ignore_index=True)

    for col in (DATETIME_START_COL, DATETIME_END_COL):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], unit="s")

    substances = list_dataset_substances(db, dataset)
    df_flags = point_ebas_flags(
        get_annotations(db, dataset.id, data_type=DataType.FLAG),
        df[DATETIME_START_COL],
        substances,
    )

    df.columns = pd.MultiIndex.from_tuples([_unflatten_column(c) for c in df.columns])

    # Add all new columns at once: one by one fragments the frame (PerformanceWarning)
    new_columns = {
        (substance, "flag"): df_flags[substance].map(_ebas_to_avoca_flag)
        for substance in substances
    }
    if for_export:
        # rename to datetime_start and datetime_end
        new_columns[("-", "datetime_start")] = df[("-", DATETIME_START_COL)]
        new_columns[("-", "datetime_end")] = df[("-", DATETIME_END_COL)]
    df = pd.concat([df, pd.DataFrame(new_columns, index=df.index)], axis=1)

    return df, df_flags


def point_ebas_flags(
    df_annotations: pd.DataFrame, dt_start: pd.Series, substances: list[str]
) -> pd.DataFrame:
    """EBAS flag codes of every point, as tuples (same index as `dt_start`).

    Applies the flags the same way as the QA tool shows them: a flag without
    substance applies to all substances, a flag with `dt_end` to every point
    starting in [dt_start, dt_end]. Flag 0 (valid) is not a flag.
    """
    n_points = len(dt_start)
    annotations = df_annotations[df_annotations["flag"] != 0]
    codes = sorted({int(flag) for flag in annotations["flag"]})
    row_of_code = {code: i for i, code in enumerate(codes)}

    position_of = {timestamp: i for i, timestamp in enumerate(dt_start)}
    order = np.argsort(dt_start.to_numpy(), kind="stable")
    sorted_starts = dt_start.to_numpy()[order]

    def mark(mask: np.ndarray, rows: pd.DataFrame) -> None:
        """Set mask[code, position] for the points the flags of `rows` apply to."""
        for row in rows.itertuples(index=False):
            code_row = row_of_code[int(row.flag)]
            if pd.isna(row.dt_end):
                position = position_of.get(row.dt_start)
                if position is not None:
                    mask[code_row, position] = True
            else:
                first = np.searchsorted(sorted_starts, np.datetime64(row.dt_start), "left")
                end = np.searchsorted(sorted_starts, np.datetime64(row.dt_end), "right")
                mask[code_row, order[first:end]] = True

    # One boolean row per flag code: the flags for all substances, then those of
    # each substance in turn (a mask per substance at once would take gigabytes
    # for long series with many substances)
    for_all = np.zeros((len(codes), n_points), dtype=bool)
    mark(for_all, annotations[annotations["substance"].isna()])
    by_substance = dict(list(annotations.groupby("substance")))

    def column(substance: str) -> np.ndarray:
        mask = for_all
        if substance in by_substance:
            mask = for_all.copy()
            mark(mask, by_substance[substance])
        # Unflagged points share the one empty tuple
        values = np.empty(n_points, dtype=object)
        values.fill(())
        flagged = np.flatnonzero(mask.any(axis=0))
        if len(flagged):
            # One tuple per distinct combination of codes, shared by its points
            flagged_mask = mask[:, flagged]
            if len(codes) < 64:
                # Sorting integers (a bit per code) is much faster than rows
                bits = np.left_shift(np.uint64(1), np.arange(len(codes), dtype=np.uint64))
                keys, which = np.unique(
                    (flagged_mask.T * bits).sum(axis=1, dtype=np.uint64),
                    return_inverse=True,
                )
                combinations = (keys[:, None] & bits) != 0
            else:
                combinations, which = np.unique(
                    flagged_mask.T, axis=0, return_inverse=True
                )
            tuples = np.empty(len(combinations), dtype=object)
            tuples[:] = [
                tuple(codes[i] for i in np.flatnonzero(combination))
                for combination in combinations
            ]
            values[flagged] = tuples[which.reshape(-1)]
        return values

    return pd.DataFrame(
        {substance: column(substance) for substance in substances},
        index=dt_start.index,
    )


def _ebas_to_avoca_flag(codes: tuple[int, ...]) -> int:
    """Combine EBAS flag codes into an avoca flag, skipping codes avoca doesn't know."""
    flag = 0
    for code in codes:
        if code in ebas_flag_to_avoca:
            flag |= ebas_flag_to_avoca[code].value
    return flag


def table_name(dataset_id: int, data_type: DataType) -> str:
    return f"{data_type.value}_{dataset_id}"


def _get_table(dataset_id: int | str, data_type: DataType, metadata: MetaData) -> Table:
    if data_type == DataType.DATASET:
        return _get_dataset_table(dataset_id, metadata)
    else:
        return _get_annotation_table(dataset_id, metadata, data_type)


def _get_dataset_table(dataset_id: int, metadata: MetaData) -> Table:
    """Base schema for a dataset's data table.

    `datetime_start` (epoch seconds, UTC) is the natural primary key. Substance
    columns (e.g. "Ethane.conc") vary per dataset and are added afterwards via
    `_ensure_dataset_data_columns`.
    """
    return Table(
        table_name(dataset_id, DataType.DATASET),
        metadata,
        Column(DATETIME_START_COL, BigInteger, primary_key=True),
        Column(DATETIME_END_COL, BigInteger, nullable=True),
        extend_existing=True,
    )


def _get_annotation_table(
    dataset_id: int, metadata: MetaData, data_type: DataType
) -> Table:
    """Create or get the SQLAlchemy Table object for a dataset's flags table.

    Supports both single points and ranges:
    - Single point: StartDatetimeIndex == EndDatetimeIndex
    - Range: StartDatetimeIndex <= EndDatetimeIndex
    """
    name = table_name(dataset_id, data_type=data_type)
    if data_type == DataType.FLAG:
        extra = [
            Column("flag", Integer, nullable=False),
            # Never NULL, for the unique index: NULLs never collide in one
            *(
                Column(key, column_type, Computed(expression, persisted=False))
                for key, column_type, expression in FLAG_KEY_COLUMNS
            ),
            Index(
                _flag_unique_index_name(name),
                "substance_key",
                "dt_start",
                "dt_end_key",
                "flag",
                unique=True,
            ),
        ]
    else:
        # TEXT: at most 65535 bytes on MySQL, see COMMENT_MAX_LENGTH
        extra = [Column("comment", Text, nullable=True)]
    return Table(
        name,
        metadata,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("substance", String(128), nullable=True),
        Column("dt_start", BigInteger, nullable=False),
        Column("dt_end", BigInteger, nullable=True),
        Column("dt_created", DateTime, nullable=False),
        Column("created_by", String(255), nullable=True),
        *extra,
        Index(_lookup_index_name(name), "substance", "dt_start", "dt_end"),
        extend_existing=True,
    )


# Generated columns of a flags table: (name, type, expression). With them, a unique
# index keeps one flag per (substance or all, dt_start, dt_end or point, flag),
# even when two requests insert the same flag at the same moment. Generated
# (VIRTUAL) columns and their indexes work on SQLite, MySQL and MariaDB alike;
# inserts leave them out.
FLAG_KEY_COLUMNS = [
    ("substance_key", String(128), "COALESCE(substance, '')"),
    ("dt_end_key", BigInteger(), "COALESCE(dt_end, -1)"),
]


def _lookup_index_name(table: str) -> str:
    return f"ix_{table}_lookup"


def _flag_unique_index_name(table: str) -> str:
    return f"uq_{table}_flag"


def create_dataset_tables(db: Session, dataset_id: int) -> None:
    """Create the data, flags and comments tables of a new dataset (with indexes).

    Call when a dataset is created; existing tables are left as they are.
    """
    metadata = MetaData()
    for data_type in DataType:
        _get_table(dataset_id, data_type, metadata)
    metadata.create_all(bind=db.connection(), checkfirst=True)


def upgrade_dataset_tables(engine: Engine) -> None:
    """Bring the tables of every dataset to the current schema. Runs at startup.

    Tables created by older versions of the app may lack the `created_by`
    column, have 32-bit `dt_start`/`dt_end` columns, or have the misnamed
    index without `substance`. Already upgraded tables are left untouched.
    """
    with Session(engine) as db:
        dataset_ids = db.exec(select(Dataset.id)).all()

    for dataset_id in dataset_ids:
        with engine.begin() as conn:
            metadata = MetaData()
            for data_type in DataType:
                _get_table(dataset_id, data_type, metadata)
            metadata.create_all(bind=conn, checkfirst=True)

            for data_type in (DataType.FLAG, DataType.COMMENT):
                _upgrade_annotation_table(
                    conn, metadata.tables[table_name(dataset_id, data_type)]
                )
            _upgrade_data_table(conn, table_name(dataset_id, DataType.DATASET))


def _upgrade_data_table(conn: Connection, table: str) -> None:
    """Older versions created a data column as BIGINT when the first file had only
    whole numbers; MySQL rounds the decimals of later values stored in it. Such
    columns become DOUBLE (values already rounded stay so: re-import their files).
    SQLite keeps decimals in an integer column, so only MySQL/MariaDB need this."""
    if conn.dialect.name not in ("mysql", "mariadb"):
        return
    quote = conn.dialect.identifier_preparer.quote_identifier
    for col in inspect(conn).get_columns(table):
        if col["name"] in (DATETIME_START_COL, DATETIME_END_COL):
            continue
        if not isinstance(col["type"], BigInteger):
            continue
        conn.execute(
            text(f"ALTER TABLE {quote(table)} MODIFY {quote(col['name'])} DOUBLE NULL")
        )
        logger.warning(
            "Data column %s.%s changed from BIGINT to DOUBLE: values imported "
            "with decimals before were rounded, re-import their files",
            table,
            col["name"],
        )


def _add_flag_key_columns(conn: Connection, table: str) -> None:
    """Add the generated key columns of a flags table (FLAG_KEY_COLUMNS), after
    removing duplicate flags (the oldest one is kept), so that its unique index
    can be created."""
    quote = conn.dialect.identifier_preparer.quote_identifier
    quoted_table = quote(table)
    # (A derived table: MySQL can't select from the table it deletes from)
    removed = conn.execute(
        text(
            f"DELETE FROM {quoted_table} WHERE id NOT IN (SELECT id FROM ("
            f"SELECT MIN(id) AS id FROM {quoted_table} "
            "GROUP BY COALESCE(substance, ''), dt_start, COALESCE(dt_end, -1), flag"
            ") AS keep)"
        )
    ).rowcount
    if removed:
        logger.warning("Removed %d duplicate flags from %s", removed, table)
    for name, column_type, expression in FLAG_KEY_COLUMNS:
        conn.execute(
            text(
                f"ALTER TABLE {quoted_table} ADD COLUMN {quote(name)} "
                f"{column_type.compile(dialect=conn.dialect)} "
                f"GENERATED ALWAYS AS ({expression}) VIRTUAL"
            )
        )


def _upgrade_annotation_table(conn: Connection, table: Table) -> None:
    inspector = inspect(conn)
    columns = {col["name"]: col for col in inspector.get_columns(table.name)}
    quoted_table = conn.dialect.identifier_preparer.quote_identifier(table.name)

    if "flag" in table.c and "substance_key" not in columns:
        _add_flag_key_columns(conn, table.name)

    if "created_by" not in columns:
        # Annotations from before the column existed are attributed to "admin"
        conn.execute(
            text(f"ALTER TABLE {quoted_table} ADD COLUMN created_by VARCHAR(255)")
        )
        conn.execute(text(f"UPDATE {quoted_table} SET created_by = 'admin'"))

    # SQLite integers are always 64 bit; MySQL/MariaDB INT is 32 bit
    if conn.dialect.name in ("mysql", "mariadb"):
        for name in ("dt_start", "dt_end"):
            if isinstance(columns[name]["type"], BigInteger):
                continue
            null = "NULL" if columns[name]["nullable"] else "NOT NULL"
            conn.execute(
                text(f"ALTER TABLE {quoted_table} MODIFY {name} BIGINT {null}")
            )

    index_names = {index["name"] for index in inspector.get_indexes(table.name)}
    # Older versions passed the column as the index name by mistake: that index
    # is called "<table>.substance" and doesn't contain the substance column
    legacy_name = f"{table.name}.substance"
    if legacy_name in index_names:
        Index(legacy_name, table.c.dt_start).drop(bind=conn)
    for index in table.indexes:
        if index.name not in index_names:
            index.create(bind=conn)


def _from_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def validate_substance_names(substances: list[str]) -> None:
    """Reject substance names the app cannot handle.

    - Backtick: names are quoted in SQL (see quote_identifier), but MySQL/MariaDB
      report column names containing a backtick with the backtick doubled, so
      such columns could not be found again.
    - Semicolon: separates point ids when several points are flagged at once.
    - Underscore: separates the parts of a point id.
    - Names differing only by case (e.g. `CO` and `Co`): the case is kept (it has a
      meaning), but a dataset's columns are named by substance, and column names
      are case-insensitive (MySQL, SQLite).
    - Names longer than SUBSTANCES_MAX_LEN (the column of the substance list).
      The data columns ("<substance>.<variable>") are checked when added, see
      `_ensure_dataset_data_columns`.
    """
    too_long = [name for name in substances if len(name) > SUBSTANCES_MAX_LEN]
    if too_long:
        raise ValueError(
            f"Substance names can have at most {SUBSTANCES_MAX_LEN} characters: "
            + ", ".join(too_long)
        )
    for char, char_name in (
        ("`", "a backtick"),
        (";", "a semicolon"),
        ("_", "an underscore"),
    ):
        invalid = [name for name in substances if char in name]
        if invalid:
            raise ValueError(
                f"Substance names must not contain {char_name} ({char}): "
                f"{', '.join(invalid)}"
            )
    _reject_case_only_differences(list(dict.fromkeys(substances)))


def _reject_case_only_differences(names: list[str], existing: str = "") -> None:
    by_lower: dict[str, str] = {}
    for name in names:
        other = by_lower.setdefault(name.lower(), name)
        if other != name:
            raise ValueError(
                f"Substance names '{other}' and '{name}' differ only by case{existing}: "
                "a dataset can't have both. Use the same spelling."
            )


def _check_dataset_substances(dataset: Dataset, substances: list[str]) -> None:
    """Refuse (ValueError) a name differing only by case from another one of the
    file or of the dataset."""
    _reject_case_only_differences(
        [substance.name for substance in dataset.substances] + list(substances),
        existing=" (the first one is already in the dataset)",
    )


def register_dataset_substances(
    db: Session, dataset: Dataset, substances: list[str]
) -> None:
    """Register substances and the dataset they are associated with.

    Substances already linked to the dataset (e.g. on a re-import) are skipped.
    A name differing only by case from one of the dataset is refused (ValueError).
    """
    _check_dataset_substances(dataset, substances)
    linked = {substance.name for substance in dataset.substances}
    names = [
        name
        for name in dict.fromkeys(substances)
        if name and name.strip() and name not in linked
    ]
    if not names:
        return
    # One query for the substances that exist; checking `substance.datasets` would
    # load every dataset of each substance
    existing = {
        substance.name: substance
        for substance in db.exec(select(Substance).where(Substance.name.in_(names)))
    }
    for name in names:
        dataset.substances.append(existing.get(name) or Substance(name=name))

    db.flush()


MetadataRow = tuple[str | None, str | None, str, str]


def get_dataset_metadata(db: Session, dataset_id: int) -> list[MetadataRow]:
    """The metadata of a dataset as (substance, variable, key, value) rows."""
    rows = db.exec(
        select(DatasetMetadata)
        .where(DatasetMetadata.dataset_id == dataset_id)
        .order_by(DatasetMetadata.id)
    )
    return [(row.substance, row.variable, row.key, row.value) for row in rows]


def replace_dataset_metadata(
    db: Session, dataset_id: int, rows: list[MetadataRow]
) -> None:
    """Replace all metadata of a dataset by (substance, variable, key, value) rows.

    A key set twice for the same column keeps the last value. Does not commit.
    """
    db.exec(delete(DatasetMetadata).where(DatasetMetadata.dataset_id == dataset_id))
    unique = {(substance, variable, key): value for substance, variable, key, value in rows}
    for (substance, variable, key), value in unique.items():
        db.add(
            DatasetMetadata(
                dataset_id=dataset_id,
                substance=substance,
                variable=variable,
                key=key,
                value=value,
            )
        )
    db.flush()


def get_qa_blocks(db: Session, dataset_id: int) -> list[QaBlock]:
    """The QA blocks of a dataset in the order of the NAS file: the global ones,
    then per column its overrides (in the order of the global blocks) and its own
    blocks."""
    blocks = db.exec(
        select(QaBlock)
        .where(QaBlock.dataset_id == dataset_id)
        .order_by(QaBlock.position, QaBlock.id)
    ).all()
    order = {block.id: index for index, block in enumerate(blocks)}
    return sorted(
        blocks,
        key=lambda block: (
            block.substance is not None,
            block.substance or "",
            block.variable or "",
            block.parent_id is None,
            order[block.parent_id] if block.parent_id is not None else order[block.id],
        ),
    )


def qa_blocks_as_values(blocks: list[QaBlock]) -> list[QaBlockValues]:
    """Blocks of `get_qa_blocks` as QaBlockValues (parents as indexes in the list)."""
    index_of_id = {block.id: index for index, block in enumerate(blocks)}
    return [
        QaBlockValues(
            block.substance,
            block.variable,
            block.values(),
            index_of_id.get(block.parent_id),
        )
        for block in blocks
    ]


def _new_qa_block(
    dataset_id: int, block: QaBlockValues, position: int, parent_id: int | None
) -> QaBlock:
    return QaBlock(
        dataset_id=dataset_id,
        substance=block.substance,
        variable=block.variable if block.substance is not None else None,
        position=position,
        parent_id=parent_id if block.substance is not None else None,
        **{key: block.values.get(key) for key in QA_FIELD_KEYS},
    )


def _delete_qa_blocks(db: Session, dataset_id: int) -> None:
    # Overrides first: they refer to their global block
    db.exec(
        delete(QaBlock).where(
            QaBlock.dataset_id == dataset_id, QaBlock.parent_id.is_not(None)
        )
    )
    db.exec(delete(QaBlock).where(QaBlock.dataset_id == dataset_id))


def replace_qa_blocks(
    db: Session, dataset_id: int, blocks: list[QaBlockValues]
) -> None:
    """Replace the QA blocks of a dataset (Manage page), in this order. A column
    block's `parent` is the index of a global block of the list. Does not commit."""
    _delete_qa_blocks(db, dataset_id)
    rows = {}
    # Global blocks first: the overrides need their ids
    for global_pass in (True, False):
        for position, block in enumerate(blocks):
            if (block.substance is None) != global_pass:
                continue
            parent = rows.get(block.parent) if block.parent is not None else None
            row = _new_qa_block(
                dataset_id, block, position, parent.id if parent else None
            )
            db.add(row)
            rows[position] = row
        db.flush()


def merge_qa_blocks(db: Session, dataset_id: int, blocks: list[QaBlockValues]) -> None:
    """Merge the QA blocks of an imported file (`qa_blocks_from_nas`) into a
    dataset's, like `merge_dataset_metadata`: the file wins on conflicts, nothing
    is removed.

    A global block of the file is the stored global block with the same measure ID
    (`qm_id`); each stored block matches one block of the file at most, in order (a
    measure can be listed twice, e.g. at two dates). A column override is the
    stored override of the same column and global block; another column block, the
    stored one of the column with the same measure ID. A block without measure ID
    matches a stored one without measure ID with the same values. A matched block gets the
    file's values (fields the file doesn't have are kept); the others are added
    after the stored ones. Does not commit.
    """
    unmatched = list(get_qa_blocks(db, dataset_id))
    next_position = max((block.position for block in unmatched), default=-1) + 1
    rows = {}
    for global_pass in (True, False):
        for index, block in enumerate(blocks):
            if (block.substance is None) != global_pass:
                continue
            parent = rows.get(block.parent) if block.parent is not None else None
            variable = block.variable if block.substance is not None else None
            qm_id = block.values.get("qm_id")

            def same(row: QaBlock) -> bool:
                if row.substance != block.substance or row.variable != variable:
                    return False
                if parent is not None:
                    return row.parent_id == parent.id
                if row.parent_id is not None:
                    return False
                if qm_id is not None:
                    return row.qm_id == qm_id
                # Without measure ID: the stored block with the same values (the
                # same file imported again), else the block would be added again
                return all(
                    getattr(row, key) == block.values.get(key) for key in QA_FIELD_KEYS
                )

            match = next((row for row in unmatched if same(row)), None)
            if match is None:
                row = _new_qa_block(
                    dataset_id, block, next_position, parent.id if parent else None
                )
                next_position += 1
            else:
                unmatched.remove(match)
                row = match
                for key, value in block.values.items():
                    setattr(row, key, value)
            db.add(row)
            rows[index] = row
        db.flush()


def move_qa_metadata(engine: Engine) -> None:
    """Move QA blocks stored as dataset metadata (keys "qa<number>.<field>", before
    QA blocks had their own table) to `QaBlock`. As in the NAS file, a column's
    block with the number of a global block overrides it. Runs at startup."""
    with Session(engine) as db:
        rows = db.exec(
            select(DatasetMetadata).where(DatasetMetadata.key.like("qa%.%"))
        ).all()
        blocks: dict[tuple, dict[str, str]] = {}
        for row in rows:
            match = re.fullmatch(r"qa(\d+)\.(\w+)", row.key or "")
            if not match or match.group(2) not in QA_FIELD_KEYS:
                continue
            variable = row.variable if row.substance is not None else None
            key = (row.dataset_id, row.substance, variable, int(match.group(1)))
            blocks.setdefault(key, {})[match.group(2)] = row.value
            db.delete(row)

        global_rows = {}
        for (dataset_id, substance, variable, number), values in sorted(
            blocks.items(), key=lambda item: item[0][1] is not None
        ):
            parent = None
            if substance is not None:
                parent = global_rows.get((dataset_id, number))
            row = _new_qa_block(
                dataset_id,
                QaBlockValues(substance, variable, values),
                number,
                parent.id if parent else None,
            )
            db.add(row)
            if substance is None:
                db.flush()
                global_rows[(dataset_id, number)] = row
        db.commit()


def merge_dataset_metadata(
    db: Session,
    dataset_id: int,
    rows: list[MetadataRow],
    columns: set[tuple[str, str]],
) -> None:
    """Merge the metadata of an imported file (rows as from `metadata_from_nas`)
    into a dataset's: the file wins on conflicts, nothing is removed because the
    file lacks it. Does not commit.

    - A value of the file is set (added, or replacing the stored one).
    - A stored value the file doesn't have is kept (e.g. edited on the Manage page).
    - The file gives a column (`columns`: its (substance, variable)) a value only
      when it differs from the global one. So when the file has a global value for
      a key, a stored value of that key for one of its columns conflicts with it
      (the file's column value is the global one) and is removed.
    """
    file_values = {(substance, variable, key): value for substance, variable, key, value in rows}
    file_global_keys = {
        key for substance, variable, key in file_values if substance is None
    }
    stored = {
        (row.substance, row.variable, row.key): row
        for row in db.exec(
            select(DatasetMetadata).where(DatasetMetadata.dataset_id == dataset_id)
        )
    }

    for (substance, variable, key), row in stored.items():
        if (
            substance is not None
            and (substance, variable) in columns
            and key in file_global_keys
            and (substance, variable, key) not in file_values
        ):
            db.delete(row)

    for (substance, variable, key), value in file_values.items():
        row = stored.get((substance, variable, key))
        if row is None:
            db.add(
                DatasetMetadata(
                    dataset_id=dataset_id,
                    substance=substance,
                    variable=variable,
                    key=key,
                    value=value,
                )
            )
        elif row.value != value:
            row.value = value
            db.add(row)
    db.flush()


def get_station_metadata(db: Session, station_code: str) -> dict[str, str]:
    rows = db.exec(
        select(StationMetadata).where(StationMetadata.station_code == station_code)
    )
    return {row.key: row.value for row in rows}


def set_station_metadata(
    db: Session, station_code: str, values: dict[str, str], replace: bool = True
) -> None:
    """Set metadata values of a station. With `replace`, the values replace all the
    station's metadata; without, only keys not set yet are added. Does not commit."""
    existing = {
        row.key: row
        for row in db.exec(
            select(StationMetadata).where(StationMetadata.station_code == station_code)
        )
    }
    for key, row in existing.items():
        if replace and key not in values:
            db.delete(row)
    for key, value in values.items():
        if key in existing:
            if replace:
                existing[key].value = value
                db.add(existing[key])
        else:
            db.add(StationMetadata(station_code=station_code, key=key, value=value))
    db.flush()


def move_station_metadata(engine: Engine, station_keys: list[str]) -> None:
    """Move station values stored as dataset metadata (before stations had their own)
    to their station. A value already set on the station is kept. Runs at startup."""
    with Session(engine) as db:
        rows = db.exec(
            select(DatasetMetadata, Dataset.station_code)
            .join(Dataset, Dataset.id == DatasetMetadata.dataset_id)
            .where(DatasetMetadata.key.in_(station_keys))
        ).all()
        for row, station_code in rows:
            if row.substance is None:
                set_station_metadata(db, station_code, {row.key: row.value}, replace=False)
            db.delete(row)
        db.commit()


# The data columns ("variables") a substance can have, in the order they are
# offered for plotting, with their names for users. Other columns come after,
# alphabetically, under their own name.
VARIABLE_LABELS = {
    "conc": "Concentration",
    # The main measurement of generic datasets (variables of a wavelength)
    "equivalent_black_carbon": "Equivalent black carbon",
    "aerosol_absorption_coefficient": "Absorption coefficient",
    "area": "Peak area",
    "rt": "Retention time",
    "w": "Peak width",
    "conc_calib": "Calibration concentration",
    "u_expanded": "Expanded uncertainty",
    "u_precision": "Precision",
}
DEFAULT_VARIABLE = "conc"


def list_dataset_variables(db: Session, dataset: Dataset) -> dict[str, list[str]]:
    """The variables of each substance of a dataset, e.g. {"ethane": ["conc", "area"]}."""
    order = list(VARIABLE_LABELS)
    variables: dict[str, list[str]] = {}
    for substance, variable in list_dataset_columns(db, dataset):
        variables.setdefault(substance, []).append(variable)
    return {
        substance: sorted(
            names,
            key=lambda name: (order.index(name) if name in order else len(order), name),
        )
        for substance, names in variables.items()
    }


def list_dataset_columns(db: Session, dataset: Dataset) -> list[tuple[str, str]]:
    """The (substance, variable) data columns of a dataset, e.g. ("ethane", "conc")."""
    names = [col["name"] for col in inspect(db.connection()).get_columns(dataset.table_name)]
    return [
        column
        for column in map(_unflatten_column, names)
        if column[0] != NON_SUBSTANCE_LEVEL
    ]


def _ensure_dataset_data_columns(
    db: Session, dataset_id: int, df: pd.DataFrame
) -> bool:
    """Add any substance columns used by df that don't yet exist on the data table.
    Whether any was added.

    A column name ("<substance>.<variable>") longer than COLUMN_NAME_MAX_LEN is
    refused (ValueError) before any column is added: MySQL wouldn't accept it.

    On MySQL / MariaDB, all in one ALTER TABLE: each one commits, and may copy
    the whole table. (SQLite adds one column per statement.)
    """
    table = table_name(dataset_id, DataType.DATASET)
    existing = {col["name"] for col in inspect(db.connection()).get_columns(table)}
    too_long = [
        name
        for name in map(_flatten_column, df.columns)
        if name not in existing and len(name) > COLUMN_NAME_MAX_LEN
    ]
    if too_long:
        raise ValueError(
            f"Substance and variable names together can have at most "
            f"{COLUMN_NAME_MAX_LEN - len(COLUMN_LEVEL_SEP)} characters: "
            + ", ".join(too_long)
        )

    additions = []
    for col in df.columns:
        name = _flatten_column(col)
        if name in (DATETIME_START_COL, DATETIME_END_COL) or name in existing:
            continue
        additions.append(
            f"ADD COLUMN {quote_identifier(db, name)} {_sql_type_for_series(df[col])}"
        )
    if not additions:
        return False

    alter = f"ALTER TABLE {quote_identifier(db, table)} "
    if db.connection().dialect.name in ("mysql", "mariadb"):
        db.exec(text(alter + ", ".join(additions)))
    else:
        for addition in additions:
            db.exec(text(alter + addition))
    return True


def _upsert_data_rows(db: Session, table: str, df: pd.DataFrame) -> None:
    """Insert the rows of df into table; for a row that already exists (same
    DATETIME_START_COL, the table's primary key), update only the columns of df.

    The other columns of an existing row (variables or substances the file
    doesn't have) keep their values, and a missing value in df (NaN) doesn't
    erase a stored one: a file without a value has nothing to say about it.

    On MySQL / MariaDB, one INSERT ... ON DUPLICATE KEY UPDATE, which the driver
    sends as a few multi-row statements. Elsewhere (portable): one select of the
    existing keys, an executemany UPDATE and a plain insert. (The driver for
    MySQL sends an executemany UPDATE as one statement per row: a re-import of
    50 000 rows would wait for 50 000 round trips, holding its locks.)
    """
    if df.empty:
        return

    connection = db.connection()
    value_columns = [name for name in df.columns if name != DATETIME_START_COL]
    target = sa_table(
        table, column(DATETIME_START_COL), *(column(name) for name in value_columns)
    )
    if connection.dialect.name in ("mysql", "mariadb"):
        _upsert_rows_mysql(connection, target, df, value_columns)
    else:
        _upsert_rows_portable(connection, target, df, value_columns)


def _upsert_rows_mysql(
    connection: Connection, target: TableClause, df: pd.DataFrame, value_columns: list[str]
) -> None:
    statement = mysql_insert(target)
    statement = statement.on_duplicate_key_update(
        {
            name: func.coalesce(statement.inserted[name], target.c[name])
            for name in value_columns
        }
        # Nothing to update: keep the row (an empty update is not allowed)
        or {DATETIME_START_COL: target.c[DATETIME_START_COL]}
    )
    connection.execute(statement, _records(df))


def _upsert_rows_portable(
    connection: Connection, target: TableClause, df: pd.DataFrame, value_columns: list[str]
) -> None:
    start = target.c[DATETIME_START_COL]
    existing_starts = set(
        connection.execute(
            select(start).where(start.in_(df[DATETIME_START_COL].tolist()))
        ).scalars()
    )
    is_existing = df[DATETIME_START_COL].isin(existing_starts)

    existing_rows = df[is_existing]
    if not existing_rows.empty and value_columns:
        # Bound parameters can't be named like the columns of an UPDATE
        param_of = {name: f"v{index}" for index, name in enumerate(value_columns)}
        statement = (
            target.update()
            .where(start == bindparam("key"))
            .values(
                {
                    name: func.coalesce(bindparam(param_of[name]), target.c[name])
                    for name in value_columns
                }
            )
        )
        connection.execute(
            statement,
            [
                {
                    "key": record[DATETIME_START_COL],
                    **{param_of[name]: record[name] for name in value_columns},
                }
                for record in _records(existing_rows)
            ],
        )

    new_rows = df[~is_existing]
    if not new_rows.empty:
        connection.execute(target.insert(), _records(new_rows))


def _records(df: pd.DataFrame) -> list[dict]:
    """The rows of df as parameters of an executemany: Python values, NaN as
    None. (Not DataFrame.to_sql: pandas wraps the database errors in its own, so
    an IntegrityError from a concurrent import would not be recognised.)"""
    return df.astype(object).where(df.notna(), None).to_dict("records")


def _insert_missing_flags(db: Session, dataset_id: int, df_flags: pd.DataFrame) -> None:
    """Insert the flags of df_flags (single-point flags, see _ebas_flags_to_db)
    that the dataset's points don't already have.

    A point already has a flag code when any existing flag gives it that code,
    the way the QA tool applies flags: a single-point flag, a range flag
    covering the point, or a flag of all substances. So re-importing a file, or
    an export of the dataset (where range flags became per-point codes), doesn't
    duplicate flags.
    """
    if df_flags.empty:
        return

    flags = _get_annotation_table(dataset_id, MetaData(), DataType.FLAG)
    existing = pd.read_sql(
        select(flags.c.substance, flags.c.dt_start, flags.c.dt_end, flags.c.flag),
        con=db.connection(),
    )

    if not existing.empty:
        # Epoch seconds, NULL as NaN: compared as datetimes, like get_annotations
        for name in (DATETIME_START_COL, DATETIME_END_COL):
            existing[name] = pd.to_datetime(existing[name], unit="s")
        starts = pd.Series(df_flags[DATETIME_START_COL].unique())
        codes = point_ebas_flags(
            existing,
            pd.to_datetime(starts, unit="s"),
            list(df_flags["substance"].unique()),
        )
        position_of = {start: position for position, start in enumerate(starts)}
        already_flagged = [
            flag in codes[substance].iat[position_of[start]]
            for substance, start, flag in zip(
                df_flags["substance"], df_flags[DATETIME_START_COL], df_flags["flag"]
            )
        ]
        df_flags = df_flags[~np.array(already_flagged, dtype=bool)]

    if df_flags.empty:
        return

    db.connection().execute(flags.insert(), _records(df_flags))


def insert_dataset(
    db: Session,
    dataset: Dataset,
    df: pd.DataFrame,
    substances: list[str],
    created_by: str | None = None,
    ebas_flags: pd.DataFrame | None = None,
    after_schema_change: Callable[[], None] | None = None,
    row_flags: pd.Series | None = None,
) -> None:
    """Insert a DataFrame into a dataset's (pre-created) data table, and link
    the dataset to its `substances`.

    `ebas_flags` (same index as `df`, one column per substance, tuples of EBAS
    flag codes) are stored as flags of the points. Without it, the avoca `flag`
    columns of `df` are used. `row_flags` (same index as `df`, tuples of EBAS
    flag codes) are stored once per point for all the substances (substance
    NULL), see avoca `split_row_flags`.

    Does not commit: the caller commits once the whole import succeeded. Schema
    changes (new substance columns) are made before anything else is written
    (the substance links, the flags, the rows), because MySQL commits the open
    transaction on `ALTER TABLE`: a failure after it must still undo them all.
    That commit also releases the row locks of the transaction (the dataset's,
    see web._ensure_unlocked): `after_schema_change` is called right after
    a schema change, before anything is written, to take them again.
    """
    _check_dataset_substances(dataset, substances)
    create_dataset_tables(db, dataset.id)

    df_for_sql = df.copy()
    # Legacy names
    df_for_sql = df_for_sql.rename(
        columns={
            "datetime_start": DATETIME_START_COL,
            "start_datetime": DATETIME_START_COL,
            "datetime_end": DATETIME_END_COL,
            "end_datetime": DATETIME_END_COL,
        }
    )

    # Stored in whole seconds: check the duplicates after the conversion, so two
    # start times in the same second are reported here, not by the database
    df_for_sql[("-", DATETIME_START_COL)] = _series_to_epoch_seconds(
        df_for_sql[("-", DATETIME_START_COL)], "start time"
    )
    if ("-", DATETIME_END_COL) in df_for_sql.columns:
        # Missing for a measurement at a single time
        df_for_sql[("-", DATETIME_END_COL)] = _series_to_epoch_seconds(
            df_for_sql[("-", DATETIME_END_COL)], "end time", allow_missing=True
        )
    starts = df_for_sql[("-", DATETIME_START_COL)]
    duplicates = starts.duplicated()
    if duplicates.any():
        times = pd.to_datetime(starts[duplicates].unique(), unit="s")
        raise ValueError(
            f"Duplicate start times (to the second) in dataset {dataset.id}: "
            + ", ".join(time.strftime("%Y-%m-%d %H:%M:%S") for time in times)
        )
    cols_to_drop = [("-", "datetime")]

    # Flags are stored in the flags table, not in the data table
    flag_cols = df_for_sql.columns[df_for_sql.columns.get_level_values(1) == "flag"]
    if ebas_flags is None and not flag_cols.empty:
        ebas_flags = pd.DataFrame(
            {col[0]: df_for_sql[col].map(_avoca_to_ebas_flags) for col in flag_cols}
        )
    cols_to_drop.extend(flag_cols)
    df_data = df_for_sql.drop(columns=cols_to_drop, errors="ignore")
    _check_finite(df_data)

    if _ensure_dataset_data_columns(db, dataset.id, df_data) and after_schema_change:
        after_schema_change()
    register_dataset_substances(db, dataset, substances)

    if ebas_flags is not None or row_flags is not None:
        df_flags = _ebas_flags_to_db(
            ebas_flags if ebas_flags is not None else pd.DataFrame(index=df.index),
            df_for_sql[("-", DATETIME_START_COL)],
            created_by=created_by,
            row_flags=row_flags,
        )
        _insert_missing_flags(db, dataset.id, df_flags)

    df_data.columns = [_flatten_column(col) for col in df_data.columns]
    _upsert_data_rows(db, dataset.table_name, df_data)


def _check_finite(df: pd.DataFrame, shown: int = 5) -> None:
    """Refuse (ValueError) infinite values: MySQL can't store them, and they are
    no measurement. Names the columns and start times of the first `shown`."""
    starts = pd.to_datetime(df[("-", DATETIME_START_COL)], unit="s")
    found = []
    for col in df.columns:
        if col[1] in (DATETIME_START_COL, DATETIME_END_COL):
            continue
        if not pd.api.types.is_float_dtype(df[col]):
            continue
        infinite = np.isinf(df[col].to_numpy())
        found += [
            f"{_flatten_column(col)} at {time:%Y-%m-%d %H:%M:%S}"
            for time in starts[infinite]
        ]
    if found:
        raise ValueError(
            f"Infinite values can't be imported ({len(found)}): "
            + ", ".join(found[:shown])
            + (", ..." if len(found) > shown else "")
        )


def _avoca_to_ebas_flags(flag: int) -> tuple[int, ...]:
    """Split an avoca flag into its EBAS flag codes."""
    return tuple(sorted({flags_to_ebas[f] for f in QA_Flag(int(flag))} - {0}))


def _ebas_flags_to_db(
    ebas_flags: pd.DataFrame,
    dt_start: pd.Series,
    created_by: str | None = None,
    row_flags: pd.Series | None = None,
) -> pd.DataFrame:
    """Convert per-point EBAS flags into a long-form DataFrame for insertion.

    One row per flag code, as a single-point flag (no dt_end), like flags set on
    points in the QA tool; the codes of `row_flags` without substance (for all
    the substances). Columns: substance, dt_start, dt_end, flag, dt_created,
    created_by.
    """
    rows = [
        (substance, start, code)
        for substance in ebas_flags.columns
        for start, codes in zip(dt_start, ebas_flags[substance])
        for code in codes
        if code != 0
    ]
    if row_flags is not None:
        rows += [
            (None, start, code)
            for start, codes in zip(dt_start, row_flags)
            for code in codes
            if code != 0
        ]
    df_flags = pd.DataFrame(rows, columns=["substance", DATETIME_START_COL, "flag"])
    df_flags[DATETIME_END_COL] = None
    df_flags["dt_created"] = datetime.now(tz=UTC)
    df_flags["created_by"] = created_by

    return df_flags


def get_dataset_variables(db: Session, dataset_id: int) -> list[DatasetVariable]:
    """The NAS variables of a generic dataset, in the order of the last file
    (then of their first import)."""
    return list(
        db.exec(
            select(DatasetVariable)
            .where(DatasetVariable.dataset_id == dataset_id)
            .order_by(DatasetVariable.position, DatasetVariable.id)
        )
    )


def save_dataset_variables(
    db: Session, dataset_id: int, variables: list[DatasetVariable]
) -> None:
    """Store the variables of an imported file (`position`: their order in it):
    a variable already stored (same column) is updated, others added.
    Variables the file doesn't have are kept. Does not commit."""
    stored = {
        (variable.substance, variable.variable): variable
        for variable in get_dataset_variables(db, dataset_id)
    }
    fields = (
        "position",
        "comp_name",
        "title",
        "unit",
        "statistics",
        "matrix",
        "characteristics",
    )
    for variable in variables:
        row = stored.get((variable.substance, variable.variable))
        if row is None:
            variable.dataset_id = dataset_id
            db.add(variable)
            continue
        for name in fields:
            setattr(row, name, getattr(variable, name))
        db.add(row)
    db.flush()


def list_dataset_substances(db: Session, dataset: Dataset) -> list[str]:
    return [s.name for s in dataset.substances]


POINT_ID_TIME_FORMAT = "%Y%m%d%H%M%S"


class PointId(NamedTuple):
    """A data point of a substance, as identified in the frontend:
    `yyyymmddHHMMSS_substance_datasetId` (substance names never contain "_").
    The frontend parses it with its own `PointId` (frontend/js/QATool.js)."""

    dt: datetime
    substance: str
    dataset_id: int

    @classmethod
    def parse(cls, text: str) -> "PointId":
        try:
            dt, substance, dataset_id = text.split("_")
            return cls(
                datetime.strptime(dt, POINT_ID_TIME_FORMAT), substance, int(dataset_id)
            )
        except ValueError as ex:
            raise ValueError(
                f"Invalid point id {text!r}, "
                "expected yyyymmddHHMMSS_substance_datasetId"
            ) from ex

    def __str__(self) -> str:
        dt = self.dt.strftime(POINT_ID_TIME_FORMAT)
        return f"{dt}_{self.substance}_{self.dataset_id}"


def build_point_ids(dataset_id: int, substance: str, dt: pd.Series) -> pd.Series:
    """The `PointId` texts of a whole datetime series."""
    return dt.dt.strftime(POINT_ID_TIME_FORMAT) + f"_{substance}_{dataset_id}"


def build_annotation_id(row_id: int, dataset_id: int) -> str:
    """Build a globally-addressable id for a flag/comment row.

    A flag/comment's own `id` is only unique within its dataset's
    flags_{id}/comments_{id} table, so the dataset id must travel with it.
    """
    return f"{row_id}_{dataset_id}"


def parse_annotation_id(annotation_id: str) -> tuple[int, int]:
    """Inverse of `build_annotation_id`. Returns (row_id, dataset_id)."""
    try:
        row_id, dataset_id = annotation_id.rsplit("_", 1)
        return int(row_id), int(dataset_id)
    except ValueError as ex:
        raise ValueError(f"Invalid annotation id: {annotation_id}") from ex


def get_annotations(
    db: Session,
    dataset_id: int,
    substance: str | None = None,
    data_type: DataType = DataType.FLAG,
    at: datetime | None = None,
) -> pd.DataFrame:
    """Get all annotations for a dataset, optionally filtered by substance, type,
    and a single timestamp.

    An annotation with substance=None applies to all substances of the dataset.
    A dt_end of None means the annotation targets a single point (dt_start);
    otherwise it applies to the whole [dt_start, dt_end] range.

    If `at` is given, only annotations relevant to that exact timestamp are
    returned: single-point annotations exactly at `at`, or ranges covering it.
    Use this when the caller only cares about one point in time - passing back
    unrelated annotations for other timestamps on the same substance would
    make callers that assume every row applies to their timestamp(s) misbehave.

    Returns:
        DataFrame with columns: id, substance, dt_start, dt_end, value, dt_created
    """

    table = _get_annotation_table(dataset_id, MetaData(), data_type)
    value_col = "flag" if data_type == DataType.FLAG else "comment"
    c = table.c

    query = select(
        c.id, c.substance, c.dt_start, c.dt_end, c[value_col], c.dt_created, c.created_by
    )
    if substance is not None:
        query = query.where(or_(c.substance == substance, c.substance.is_(None)))
    if at is not None:
        at_seconds = datetime_to_epoch_seconds(at)
        query = query.where(
            or_(
                and_(c.dt_end.is_(None), c.dt_start == at_seconds),
                and_(
                    c.dt_end.is_not(None),
                    c.dt_start <= at_seconds,
                    c.dt_end >= at_seconds,
                ),
            )
        )

    df = pd.read_sql(sql=query, con=db.connection(), parse_dates=["dt_created"])
    # dt_start/dt_end are stored as epoch seconds (UTC)
    df["dt_start"] = pd.to_datetime(df["dt_start"], unit="s")
    df["dt_end"] = pd.to_datetime(df["dt_end"], unit="s")

    return df


def find_matching_flag(
    db: Session,
    dataset_id: int,
    substance: str | None,
    dt_start: int,
    dt_end: int | None,
    flag: int,
) -> int | None:
    """Return the id of an existing flag row with the exact same
    (substance, dt_start, dt_end, flag), or None if there isn't one.

    Used to avoid inserting duplicate flags for a point/range that's already
    flagged the same way (e.g. re-importing a file, or flagging the same
    point twice through the UI).
    """
    metadata = MetaData()
    flag_table = _get_annotation_table(dataset_id, metadata, DataType.FLAG)

    conditions = [flag_table.c.dt_start == dt_start, flag_table.c.flag == flag]
    conditions.append(
        flag_table.c.substance.is_(None)
        if substance is None
        else flag_table.c.substance == substance
    )
    conditions.append(
        flag_table.c.dt_end.is_(None)
        if dt_end is None
        else flag_table.c.dt_end == dt_end
    )

    return db.execute(select(flag_table.c.id).where(*conditions)).scalars().first()


def flag_points(
    db: Session,
    dataset_id: int,
    points: list[tuple[str | None, int]],
    flag: int,
    comment: str,
    created_by: str,
    created_at: datetime,
) -> list[int]:
    """Flag single points, given as (substance or None for all, dt_start), and
    comment them if `comment` is given. Returns the flag id of each point, in order.

    A point already flagged with the same value keeps its flag (no duplicate). A
    fixed number of queries, however many points.
    """
    if not points:
        return []
    metadata = MetaData()
    flag_table = _get_annotation_table(dataset_id, metadata, DataType.FLAG)
    comment_table = _get_annotation_table(dataset_id, metadata, DataType.COMMENT)
    unique_points = list(dict.fromkeys(points))
    starts = [dt_start for _, dt_start in unique_points]

    def existing_flags() -> dict[tuple[str | None, int], int]:
        rows = db.execute(
            select(flag_table.c.id, flag_table.c.substance, flag_table.c.dt_start)
            .where(
                flag_table.c.flag == flag,
                flag_table.c.dt_end.is_(None),
                flag_table.c.dt_start.between(min(starts), max(starts)),
            )
            .order_by(flag_table.c.id.desc())
        )
        # The oldest flag wins when there are duplicates
        return {(row.substance, row.dt_start): row.id for row in rows}

    flag_ids = existing_flags()
    missing = [point for point in unique_points if point not in flag_ids]
    if missing:
        db.execute(
            flag_table.insert(),
            [
                {
                    "substance": substance,
                    "dt_start": dt_start,
                    "dt_end": None,
                    "dt_created": created_at,
                    "flag": flag,
                    "created_by": created_by,
                }
                for substance, dt_start in missing
            ],
        )
        flag_ids = existing_flags()

    if comment:
        db.execute(
            comment_table.insert(),
            [
                {
                    "substance": substance,
                    "dt_start": dt_start,
                    "dt_end": None,
                    "dt_created": created_at,
                    "comment": comment,
                    "created_by": created_by,
                }
                for substance, dt_start in unique_points
            ],
        )
    return [flag_ids[point] for point in points]


def delete_dataset_storage(db: Session, dataset_id: int) -> None:
    """Delete all storage for a dataset including tables and related records."""
    metadata = MetaData()

    # Get table objects
    tables = {
        data_type: _get_table(dataset_id, data_type, metadata) for data_type in DataType
    }

    # Drop tables (on the session's connection: another connection would wait
    # for the session's locks on MySQL)
    for table in tables.values():
        table.drop(bind=db.connection(), checkfirst=True)

    # Delete related records using SQLModel
    stmt = select(DatasetSubstanceLink).where(
        DatasetSubstanceLink.dataset_id == dataset_id
    )
    for row in db.scalars(stmt).all():
        db.delete(row)


def remove_dataset(db: Session, dataset_id: int) -> None:
    """Delete a dataset completely: tables, substance links, metadata, persons and the row.

    Does not commit.
    """
    delete_dataset_storage(db, dataset_id)
    db.exec(delete(DatasetMetadata).where(DatasetMetadata.dataset_id == dataset_id))
    db.exec(delete(DatasetVariable).where(DatasetVariable.dataset_id == dataset_id))
    _delete_qa_blocks(db, dataset_id)
    db.exec(delete(DatasetPerson).where(DatasetPerson.dataset_id == dataset_id))
    db.exec(delete(Dataset).where(Dataset.id == dataset_id))
