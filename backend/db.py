import logging
from collections.abc import Generator

from sqlalchemy import func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlmodel import SQLModel, Session, create_engine, delete

from .config import settings

logger = logging.getLogger(__name__)

engine = create_engine(settings.sqlalchemy_database_url, pool_pre_ping=True)


def init_db() -> None:
    from . import models  # noqa: F401

    SQLModel.metadata.create_all(engine)
    upgrade_schema(engine)
    make_substance_names_case_sensitive(engine)
    add_dataset_unique_index(engine)


def add_dataset_unique_index(engine: Engine) -> None:
    """Add the unique index of datasets (`DATASET_UNIQUE_INDEX`) to a table created
    before it existed (`create_all` doesn't change existing tables). Datasets
    already duplicated can't be merged automatically: they are logged and the
    index is not added until they are removed by hand."""
    from .models import DATASET_UNIQUE_INDEX, Dataset

    with engine.begin() as conn:
        indexes = {index["name"] for index in inspect(conn).get_indexes("dataset")}
        if DATASET_UNIQUE_INDEX in indexes:
            return
        duplicates = conn.execute(
            select(
                Dataset.station_code,
                Dataset.start_date,
                Dataset.revision,
                func.group_concat(Dataset.id),
            )
            .group_by(Dataset.station_code, Dataset.start_date, Dataset.revision)
            .having(func.count() > 1)
        ).all()
        if duplicates:
            for station, start, revision, ids in duplicates:
                logger.warning(
                    "Datasets %s are the same (station %s, start %s, revision %s): "
                    "delete all but one to allow the unique index %s",
                    ids,
                    station,
                    start,
                    revision,
                    DATASET_UNIQUE_INDEX,
                )
            return
        next(
            index
            for index in Dataset.__table__.indexes
            if index.name == DATASET_UNIQUE_INDEX
        ).create(bind=conn)


def upgrade_schema(engine: Engine) -> None:
    """Add the columns added to the models since a table was created.

    `create_all` creates missing tables but doesn't change existing ones. New
    columns of existing tables must be nullable (old rows get NULL).
    """
    with engine.begin() as conn:
        quote = conn.dialect.identifier_preparer.quote_identifier
        inspector = inspect(conn)
        for table in SQLModel.metadata.sorted_tables:
            existing = {col["name"] for col in inspector.get_columns(table.name)}
            missing = [col for col in table.columns if col.name not in existing]
            if table.name == "datasetmetadata" and any(
                col.name == "substance" for col in missing
            ):
                # Earlier NAS imports stored values as JSON, unusable for the export
                conn.execute(delete(table))
            if table.name == "datasetvariable" and missing:
                _recreate_dataset_variables(conn, table)
                continue
            for col in missing:
                if not col.nullable:
                    raise RuntimeError(f"Cannot add non-nullable column {col}")
                col_type = col.type.compile(dialect=conn.dialect)
                conn.execute(
                    text(
                        f"ALTER TABLE {quote(table.name)} "
                        f"ADD COLUMN {quote(col.name)} {col_type}"
                    )
                )


def _recreate_dataset_variables(conn, table) -> None:
    """The variables of generic datasets were first stored one per substance
    (named by their title, column "<title>.value"), then grouped (see
    generic_nas): the table is created again. The generic datasets imported
    before have columns the next imports don't use: logged, to be removed and
    imported again."""
    datasets = conn.execute(
        text("SELECT id, name FROM dataset WHERE data_type = 'generic'")
    ).all()
    table.drop(conn)
    table.create(conn)
    if datasets:
        logger.warning(
            "Variables of generic datasets stored the old way, removed: remove these "
            "datasets and import their NAS files again: "
            + ", ".join(f"{name} (id {dataset_id})" for dataset_id, name in datasets)
        )


def make_substance_names_case_sensitive(engine: Engine) -> None:
    """MySQL: compare substance names case-sensitively (SUBSTANCE_NAME_TYPE), also
    in a table created before. Existing names stay unique, so it can't fail on
    the data."""
    if engine.dialect.name not in ("mysql", "mariadb"):
        return
    from .models import SUBSTANCE_NAME_COLLATION, SUBSTANCES_MAX_LEN

    with engine.begin() as conn:
        collation = conn.execute(
            text(
                "SELECT COLLATION_NAME FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'substance' "
                "AND COLUMN_NAME = 'name'"
            )
        ).scalar()
        if collation and collation != SUBSTANCE_NAME_COLLATION:
            conn.execute(
                text(
                    f"ALTER TABLE substance MODIFY name VARCHAR({SUBSTANCES_MAX_LEN}) "
                    f"CHARACTER SET utf8mb4 COLLATE {SUBSTANCE_NAME_COLLATION} NOT NULL"
                )
            )


def get_db() -> Generator[Session, None, None]:
    with Session(engine) as db:
        yield db
