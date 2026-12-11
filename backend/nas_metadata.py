"""EBAS metadata of datasets, with the fields and value formats of ebas-io.

Values are stored as the text written in the NAS file header (e.g. `74.0 m` for
the station altitude), under the ebas-io key (e.g. `station_altitude`). A value can
be global or set for one data column (substance and variable, e.g. benzene/conc),
overriding the global value for that column.

QA blocks ("QA1 measure ID", "QA1 date"...) are objects of their own (`QaBlock`,
fields `QA_FIELDS`): `qa_blocks_from_nas` reads them, `apply_qa_blocks` writes them
numbered QA1, QA2...

Persons (originator, submitter) and the organization are not stored here: they
come from the `Person` and `Institution` tables.
"""

import itertools
import re
from dataclasses import dataclass
from typing import Any

from avoca.bindings.ebas import nas_variable_columns
from ebas.io.ebasmetadata import EbasMetadata, EbasMetadataError, EbasMetadataWarning
from ebas.io.file import EBAS_IOFORMAT_NASA_AMES
from ebas.io.file.nasa_ames import EbasNasaAmes
from nilutility.datatypes import DataObject

from .models import METADATA_VALUE_MAX_LEN, QA_FIELD_KEYS

# The keys of data level 0 are a superset of the others' (e.g. the AE33
# "Mass absorption cross section", only allowed for level 0)
_EBAS = EbasMetadata("EBAS_1.1", EBAS_IOFORMAT_NASA_AMES, data_level="0")

# Set by the app or by ebas-io when writing the file
AUTOMATIC_KEYS = {
    "datadef",
    "type",
    "timezone",
    "filename",
    "creation_time",
    "export_state",
    "export_filter",
    "startdate",
    "revdate",
    "station_code",
    "originator",
    "submitter",
    "org",
}
# Required by EBAS but filled in by ebas-io from the data when not set
_FILLED_BY_EBAS = {"period", "resolution", "regime", "matrix", "comp_name"}
# Projects: line 5 of the file header (not a tag), required to read the file back
_PROJECTS = "projects"
# Set per column from the data column itself (avoca writes them)
_COLUMN_KEYS = {"comp_name", "title", "statistics"}

# The data columns are called `conc` in the app and `C` in avoca
_AVOCA_VARIABLE = {"conc": "C"}
_APP_VARIABLE = {v: k for k, v in _AVOCA_VARIABLE.items()}


@dataclass(frozen=True)
class MetadataField:
    key: str
    # Name in the NAS file header
    tag: str
    is_global: bool
    per_column: bool
    # Needed for a NAS file and not filled in automatically
    required: bool
    # Describes the station: set per station, not per dataset
    station: bool = False


def _build_fields() -> tuple[dict[str, MetadataField], dict[str, MetadataField]]:
    """The metadata fields, and the fields of a QA block (`QA_FIELDS`)."""
    fields = {}
    qa_fields = {}
    definitions = sorted(_EBAS.metadata_keys.values(), key=lambda d: d["sortorder"])
    for definition in definitions:
        key = definition["key"]
        if key in AUTOMATIC_KEYS:
            continue
        is_global = bool(definition["main"] & 3) or key == _PROJECTS
        per_column = (
            bool(definition["vname"]) and key not in _COLUMN_KEYS and key != _PROJECTS
        )
        if "QA_block" in definition:
            # Tag without number, e.g. "QA measure ID"
            qa_fields[key] = MetadataField(
                key, definition["tag"], is_global, per_column, False
            )
            continue
        required = (
            bool(definition["main"] & 2) and key not in _FILLED_BY_EBAS
        ) or key == _PROJECTS
        station = key.startswith("station_") or key == "platform_code"
        fields[key] = MetadataField(
            key,
            definition["tag"],
            is_global,
            per_column and not station,
            required,
            station,
        )
    return fields, qa_fields


FIELDS, QA_FIELDS = _build_fields()
REQUIRED_KEYS = [key for key, field in FIELDS.items() if field.required]
STATION_KEYS = [key for key, field in FIELDS.items() if field.station]
# The model has a column per QA field
assert set(QA_FIELDS) == set(QA_FIELD_KEYS), set(QA_FIELDS) ^ set(QA_FIELD_KEYS)


def _definition(key: str) -> dict[str, Any]:
    return _EBAS.metadata_keys[key]


def _any_field(key: str) -> MetadataField:
    field = FIELDS.get(key) or QA_FIELDS.get(key)
    if field is None:
        raise ValueError(f"Unknown metadata field '{key}'")
    return field


def get_field(key: str, column: bool = False, station: bool = False) -> MetadataField:
    """The field of `key`; raises ValueError if unknown or not allowed there.

    `station`: for the metadata of a station, else of a dataset.
    """
    field = FIELDS.get(key)
    if field is None:
        raise ValueError(f"Unknown metadata field '{key}'")
    if field.station and not station:
        raise ValueError(
            f"'{field.tag}' describes the station: set it in Manage → Stations"
        )
    if station and not field.station:
        raise ValueError(f"'{field.tag}' is not station metadata")
    if column and not field.per_column:
        raise ValueError(f"'{field.tag}' cannot be set for a single column")
    if not column and not field.is_global:
        raise ValueError(f"'{field.tag}' can only be set for a single column")
    return field


def parse_value(key: str, text: str) -> Any:
    """Convert the text of a value into the value ebas-io uses.

    Raises ValueError with ebas-io's message for invalid values.
    """
    field = _any_field(key)
    if key == _PROJECTS:
        return [p for p in re.split(r"[,\s]+", text) if p]
    parser = _definition(key).get("parser")
    if parser is None:
        return text
    try:
        return parser(text)
    except EbasMetadataError as ex:
        raise ValueError(f"{field.tag}: {ex}") from ex
    except EbasMetadataWarning as ex:
        return ex.retval


def format_value(key: str, value: Any) -> str:
    """Text of a value as written in the NAS file header."""
    return str(_definition(key)["printer"](value))


def normalize_value(key: str, text: str) -> str:
    """Check a value entered by a user and return it as stored (e.g. `74m` -> `74.0 m`)."""
    text = text.strip()
    if not text:
        raise ValueError(f"'{_any_field(key).tag}' is empty")
    value = format_value(key, parse_value(key, text))
    if len(value) > METADATA_VALUE_MAX_LEN:
        raise ValueError(
            f"'{_any_field(key).tag}' can have at most {METADATA_VALUE_MAX_LEN} characters"
        )
    return value


def _column_of(column: tuple[str, str]) -> tuple[str, str]:
    """avoca column -> (substance, variable) of the app."""
    substance, variable = column
    return substance, _APP_VARIABLE.get(variable, variable)


def gc_variable_columns(nas: EbasNasaAmes) -> list[tuple[str, str] | None]:
    """The (substance, variable) column of the app of each variable of a NAS file
    of a gas chromatograph (None for a variable of no column, e.g. the
    calibration status)."""
    return [
        None if column is None or column[0] == "-" else _column_of(column)
        for column in nas_variable_columns(nas)
    ]


def nas_metadata_columns(
    nas: EbasNasaAmes, columns: list[tuple[str, str] | None] | None = None
) -> set[tuple[str, str]]:
    """The (substance, variable) columns of a read NAS file that metadata rows of
    `metadata_from_nas` can belong to.

    `columns`: the column of each variable of the file (None: none), by default
    those of a gas chromatograph file (`gc_variable_columns`)."""
    if columns is None:
        columns = gc_variable_columns(nas)
    return {column for column in columns if column is not None}


def numbered_qa_blocks(qa_blocks) -> list[tuple[int, DataObject]]:
    """The QA blocks of global or column metadata with their numbers. Blocks
    without a number in the file ("QA measure ID", read as -1 or None) get the
    lowest numbers no other block has, in order: several unnumbered blocks don't
    all become block 1."""
    blocks = list(qa_blocks or [])
    used = {qa.get("qa_number") for qa in blocks}
    free = (number for number in itertools.count(1) if number not in used)
    numbered = []
    for qa in blocks:
        number = qa.get("qa_number")
        numbered.append((number if number and number >= 1 else next(free), qa))
    return numbered


@dataclass
class QaBlockValues:
    """A QA block of a NAS file or of the Manage page: its column (None: global),
    its field values as text (QA_FIELDS keys), and for a column block overriding a
    global block, `parent`: the index of that global block in the same list."""

    substance: str | None
    variable: str | None
    values: dict[str, str]
    parent: int | None = None


def qa_blocks_from_nas(
    nas: EbasNasaAmes, columns: list[tuple[str, str] | None] | None = None
) -> list[QaBlockValues]:
    """The QA blocks of a read NAS file: the global ones in the order of their
    numbers, then those of the columns. A column block with the number of a global
    block overrides it for the column (its values are only the fields it sets).
    `columns`: the column of each variable of the file, see
    `nas_metadata_columns`."""
    if columns is None:
        columns = gc_variable_columns(nas)

    def numbered(qa_blocks) -> list[tuple[int, dict[str, str]]]:
        result = []
        for number, qa in sorted(numbered_qa_blocks(qa_blocks), key=lambda item: item[0]):
            values = {
                key: format_value(key, value)
                for key, value in qa.items()
                if key in QA_FIELDS and value is not None
            }
            values = {key: text for key, text in values.items() if text}
            if values:
                result.append((number, values))
        return result

    result = []
    index_of_number = {}
    for number, values in numbered(nas.metadata.get("qa")):
        index_of_number[number] = len(result)
        result.append(QaBlockValues(None, None, values))
    for var, column in zip(nas.variables, columns):
        if column is None:
            continue
        substance, variable = column
        for number, values in numbered(var.metadata.get("qa")):
            result.append(
                QaBlockValues(substance, variable, values, index_of_number.get(number))
            )
    return result


def _var_index_of(
    nas: EbasNasaAmes, columns: list[tuple[str, str] | None] | None
) -> dict[tuple[str, str], int]:
    """The index of the variable of each (substance, variable) column of the app
    in a NAS object. `columns`: the column of each variable, by default those of
    a gas chromatograph file (`gc_variable_columns`)."""
    if columns is None:
        columns = gc_variable_columns(nas)
    return {column: index for index, column in enumerate(columns) if column is not None}


def apply_qa_blocks(
    nas: EbasNasaAmes,
    blocks: list[QaBlockValues],
    columns: list[tuple[str, str] | None] | None = None,
) -> None:
    """Set QA blocks on a NAS object: the global ones numbered QA1, QA2... in their
    order; a column block overriding one gets its number, other column blocks the
    numbers after the global ones. Blocks of columns that are not exported are
    skipped. Call after the data is set (like `apply_metadata`). `columns`: the
    column of each variable, see `_var_index_of`."""
    var_index_of = _var_index_of(nas, columns)
    number_of = {}
    for index, block in enumerate(blocks):
        if block.substance is None:
            number_of[index] = len(number_of) + 1
            qa = _qa_block(nas.metadata, number_of[index])
            for key, text in block.values.items():
                qa[key] = parse_value(key, text)

    next_number: dict[int, int] = {}
    for block in blocks:
        if block.substance is None:
            continue
        var_index = var_index_of.get((block.substance, block.variable))
        if var_index is None:
            continue
        values = block.values
        if block.parent is not None:
            number = number_of[block.parent]
            # ebas-io needs the whole block, and writes only what differs from the
            # global block (reading gives back only that)
            values = {**blocks[block.parent].values, **block.values}
        else:
            number = next_number.get(var_index, len(number_of) + 1)
            next_number[var_index] = number + 1
        qa = _qa_block(nas.variables[var_index].metadata, number)
        for key, text in values.items():
            qa[key] = parse_value(key, text)


def metadata_from_nas(
    nas: EbasNasaAmes, columns: list[tuple[str, str] | None] | None = None
) -> list[tuple[str | None, str | None, str, str]]:
    """The metadata of a read NAS file as (substance, variable, key, text) rows,
    without the QA blocks (`qa_blocks_from_nas`).

    Values of a column equal to the global value are not repeated. `columns`:
    the column of each variable of the file, see `nas_metadata_columns`.
    """
    if columns is None:
        columns = gc_variable_columns(nas)
    rows: list[tuple[str | None, str | None, str, str]] = []

    def add(substance, variable, key, value):
        if value is None or key not in FIELDS:
            return
        text = format_value(key, value)
        if text:
            rows.append((substance, variable, key, text))

    # QA blocks: see qa_blocks_from_nas
    for key, value in nas.metadata.items():
        if key != "qa":
            add(None, None, key, value)

    for var, column in zip(nas.variables, columns):
        if column is None:
            continue
        substance, variable = column
        for key, value in var.metadata.items():
            if key != "qa" and key not in _COLUMN_KEYS and value != nas.metadata.get(key):
                add(substance, variable, key, value)

    return rows


def apply_metadata(
    nas: EbasNasaAmes,
    rows: list[tuple[str | None, str | None, str, str]],
    columns: list[tuple[str, str] | None] | None = None,
) -> None:
    """Set (substance, variable, key, text) rows on a NAS object.

    Call after the data is set (avoca `set_dataframe`): column values go to the
    variables of their column. Values of columns that are not exported are skipped.
    `columns`: the column of each variable, see `_var_index_of`.
    """
    var_index_of = _var_index_of(nas, columns)
    for substance, variable, key, text in rows:
        var_index = None
        if substance is not None:
            var_index = var_index_of.get((substance, variable))
            if var_index is None:
                continue
        target = nas.metadata if var_index is None else nas.variables[var_index].metadata
        target[key] = parse_value(key, text)


def _qa_block(metadata: DataObject, number: int) -> DataObject:
    """The QA block `number` of global or variable metadata, added if missing.

    (`EbasNasaAmes.set_qa` only works once ebas-io has read or written the object.)
    """
    if metadata.get("qa") is None:
        metadata["qa"] = []
    for qa in metadata["qa"]:
        if qa.get("qa_number") == number:
            return qa
    qa = DataObject(
        {d["key"]: None for d in _EBAS.metadata if "QA_block" in d}, qa_number=number
    )
    metadata["qa"].append(qa)
    return qa


def missing_fields(
    global_keys: set[str],
    station_code: str,
    has_originator: bool,
    has_submitter: bool,
    organization_lab_code: str | None,
    has_organization: bool,
) -> list[str]:
    """Names (as in the NAS header) of the fields a NAS file needs that are not set.

    The laboratory code defaults to the code of the organization, and ebas-io
    derives the platform code from EBAS station codes (DE0002R -> DE0002S).
    """
    missing = []
    ebas_station = re.fullmatch(r"[A-Z]{2}\d{4}[A-Z]", station_code)
    if not ebas_station:
        missing.append("Station code in EBAS format (e.g. CH0001G)")
    if not has_originator:
        missing.append("Originator")
    if not has_organization:
        missing.append("Organization")
    if not has_submitter:
        missing.append("Submitter")
    for key in REQUIRED_KEYS:
        if key in global_keys or (key == "lab_code" and organization_lab_code):
            continue
        if key == "platform_code" and ebas_station:
            continue
        field = FIELDS[key]
        missing.append(f"{field.tag} (station)" if field.station else field.tag)
    return missing
