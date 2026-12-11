"""NAS files of instruments other than gas chromatographs (avoca
`NasDataType.GENERIC`), stored like gas chromatograph data: a substance with
several variables, column "<substance>.<variable>".

The variables are grouped as the variables of a compound (concentration, peak
area...) are, by what they apply to (`name_variables`):

- substance: the wavelength (`370nm`), else the matrix (`instrument` for the
  flows, temperatures, status..., `aerosol`...);
- variable: the component name (`equivalent_black_carbon`), followed by what
  tells it apart from the other variables of its substance with the same
  component, only when needed (`equivalent_black_carbon_filter-spot-1`,
  `flow_rate_total-sample-flow`, `aerosol_absorption_coefficient_percentile-84-13`).

Names come from the EBAS vocabulary, not from the titles (free text of each data
provider). The variables are recognised in the next files by what tells them
apart (`VariableKey`), and keep their names. Wavelengths are grouped only when
they are equal (525 nm and 520 nm are two substances).

Flags (`GenericFile`): the app has flags per substance (as for gas
chromatographs, the variables of a compound share theirs). The flags of the
variables of a substance are merged; flags meaning "missing" only when all its
variables have them (a missing variable doesn't make the others missing).
Flags the file gives all the substances of a row (e.g. one shared flag column)
are stored once for the whole row (avoca `split_row_flags`), when the file has
all the variables of the dataset. The flags of the `instrument` variables apply
to the whole row too (an instrument problem invalidates all its measurements).

Export (`set_generic_dataframe`): a NAS variable per stored variable, written
from what it was read as (component, title, unit, characteristics, statistics,
matrix), each with the flags of its substance (and of its row).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import pandas as pd
from avoca.bindings.ebas_generic import (
    MISSING_FLAG,
    VALUE,
    NasColumn,
    nas_to_dataframe,
    set_dataframe_generic,
    split_row_flags,
)
from ebas.domain.basic_domain_logic.flags import get_flag_summary
from ebas.io.file.nasa_ames import EbasNasaAmes

from .models import INSTRUMENT_SUBSTANCE, DatasetVariable

# Characteristics making the substance of a variable (the first one it has), and
# the name of the substance from the value
GROUPING_CHARACTERISTICS: dict[str, Callable[[Any], str]] = {
    "Wavelength": lambda value: f"{_name_part(value, '+.')}nm",
}
# Substance of the variables without grouping characteristic nor matrix
OTHER_SUBSTANCE = "other"
# Statistics not written in variable names
DEFAULT_STATISTICS = "arithmetic mean"

VariableKey = tuple[str, str | None, str | None, str]


def _number(value: Any) -> str:
    """370.0 -> "370", 532.5 -> "532.5" (text unchanged)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:g}"
    return str(value)


def _name_part(value: Any, allowed: str) -> str:
    """`value` as a part of a name: other characters than letters, digits and
    `allowed` replaced by `-` (`_` separates point ids, `.` substance and
    variable in column names). Negative numbers start with "minus"."""
    text = _number(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value < 0:
        text = "minus" + _number(-value)
    text = re.sub(rf"[^0-9A-Za-z{allowed}]+", "-", text)
    return text.strip("-")


def _characteristics_json(characteristics: dict[str, Any]) -> str:
    return json.dumps(characteristics, sort_keys=True)


def variable_key(variable: DatasetVariable) -> VariableKey:
    """What tells a variable apart from the others of its dataset."""
    return (
        variable.comp_name,
        variable.statistics,
        variable.matrix,
        variable.characteristics,
    )


def substance_of(variable: DatasetVariable) -> str:
    """The substance of a variable: its grouping characteristic (wavelength),
    else its matrix."""
    characteristics = json.loads(variable.characteristics)
    for ct_type, name in GROUPING_CHARACTERISTICS.items():
        if ct_type in characteristics:
            return name(characteristics[ct_type])
    if variable.matrix:
        return _name_part(variable.matrix, "+.-") or OTHER_SUBSTANCE
    return OTHER_SUBSTANCE


def _attributes(variable: DatasetVariable) -> dict[str, Any]:
    """What may tell apart variables of a substance with the same component, in
    the order written in names: the other characteristics (by type), the
    statistics (None if the default) and the matrix."""
    characteristics = json.loads(variable.characteristics)
    attributes: dict[str, Any] = {
        f"characteristic {ct_type}": value
        for ct_type, value in sorted(characteristics.items())
        if ct_type not in GROUPING_CHARACTERISTICS
    }
    attributes["statistics"] = (
        None if variable.statistics == DEFAULT_STATISTICS else variable.statistics
    )
    attributes["matrix"] = variable.matrix
    return attributes


def _variable_name(variable: DatasetVariable, group: list[DatasetVariable]) -> str:
    """The component name of `variable`, followed by its values of the attributes
    that differ between the variables of its `group` (same substance and
    component)."""
    attributes = [_attributes(other) for other in group]
    names: list[str] = []
    for attribute in attributes:
        names += [name for name in attribute if name not in names]
    own = _attributes(variable)
    parts = [_name_part(variable.comp_name, "_+-")]
    for name in names:
        if len({repr(attribute.get(name)) for attribute in attributes}) < 2:
            continue
        if own.get(name) is not None:
            parts.append(_name_part(own[name], "+-"))
    return "_".join(part for part in parts if part)


def variable_label(
    variable: DatasetVariable, component_labels: dict[str, str] | None = None
) -> str:
    """The name of a variable for users, e.g. "Equivalent black carbon, filter
    spot 1": the label of its component (in `component_labels`, else its name),
    then what tells it apart (see `name_variables`)."""
    component = _name_part(variable.comp_name, "_+-")
    label = (component_labels or {}).get(variable.comp_name) or (
        variable.comp_name.replace("_", " ").capitalize()
    )
    if not variable.variable.startswith(component):
        return variable.variable
    # The values written in the name, as they are ("percentile:84.13")
    value_of = {
        _name_part(value, "+-"): _number(value)
        for value in _attributes(variable).values()
        if value is not None
    }
    parts = [part for part in variable.variable[len(component) :].split("_") if part]
    return ", ".join(
        [label] + [value_of.get(part, part.replace("-", " ")) for part in parts]
    )


def _file_variables(
    nas: EbasNasaAmes, columns: list[NasColumn]
) -> list[DatasetVariable]:
    """A `DatasetVariable` (without dataset nor name) per variable of the file.
    Statistics and matrix as they apply to the variable (its own, or the file's)."""
    return [
        DatasetVariable(
            substance="",
            variable="",
            position=vnum,
            comp_name=column.comp_name,
            title=column.title,
            unit=column.unit,
            statistics=nas.get_meta_for_var(vnum, "statistics"),
            matrix=nas.get_meta_for_var(vnum, "matrix"),
            characteristics=_characteristics_json(column.characteristics),
        )
        for vnum, column in enumerate(columns)
    ]


def _describe(variable: DatasetVariable) -> str:
    parts = [variable.comp_name]
    parts += [
        f"{name}={value}"
        for name, value in json.loads(variable.characteristics).items()
    ]
    if variable.statistics:
        parts.append(f"statistics={variable.statistics}")
    if variable.matrix:
        parts.append(f"matrix={variable.matrix}")
    if variable.title:
        parts.append(f"title {variable.title}")
    return ", ".join(parts)


def _column(variable: DatasetVariable) -> str:
    return f"{variable.substance}.{variable.variable}"


def name_variables(
    variables: list[DatasetVariable], stored: list[DatasetVariable]
) -> None:
    """Set the column (`substance`, `variable`) of the variables of a file: the
    column of the stored variable they are (same `variable_key`), else from what
    they are (see the module).

    Raises ValueError if two variables of the file can't be told apart, or if a
    new variable would get the column of another one.
    """
    by_key: dict[VariableKey, DatasetVariable] = {}
    for variable in variables:
        other = by_key.setdefault(variable_key(variable), variable)
        if other is not variable:
            raise ValueError(
                "Two variables of the file can't be told apart (same component, "
                f"characteristics, statistics and matrix): {_describe(variable)}"
            )

    stored_of_key = {variable_key(variable): variable for variable in stored}
    new = []
    for variable in variables:
        known = stored_of_key.get(variable_key(variable))
        if known is None:
            variable.substance = substance_of(variable)
            new.append(variable)
        else:
            variable.substance = known.substance
            variable.variable = known.variable

    # The variables of the dataset after the import, by substance and component
    all_variables = list(variables) + [
        variable for key, variable in stored_of_key.items() if key not in by_key
    ]
    groups: dict[tuple[str, str], list[DatasetVariable]] = {}
    for variable in all_variables:
        groups.setdefault((variable.substance, variable.comp_name), []).append(
            variable
        )
    for variable in new:
        group = groups[(variable.substance, variable.comp_name)]
        variable.variable = _variable_name(variable, group)

    # Column names are case-insensitive (MySQL, SQLite)
    new_ids = {id(variable) for variable in new}
    taken: dict[str, DatasetVariable] = {}
    for variable in all_variables:
        other = taken.setdefault(_column(variable).lower(), variable)
        if other is not variable:
            if id(variable) in new_ids and id(other) not in new_ids:
                variable, other = other, variable
            raise ValueError(
                f"Variable {_column(other)} ({_describe(other)}) has the column "
                f"name of another variable of the dataset, {_column(variable)} "
                f"({_describe(variable)}), the case aside"
            )


@lru_cache(maxsize=None)
def means_missing(code: int) -> bool:
    """Whether an EBAS flag code means the value is missing (999, 980...)."""
    try:
        return bool(get_flag_summary((code,), want_issues=False)[2])
    except Exception:  # unknown code: refused when exported
        return False


def _merged_codes(cells: tuple[tuple[int, ...], ...]) -> tuple[int, ...]:
    """The codes of a substance from the codes of its variables: all the codes,
    those meaning missing only if all the variables have them."""
    missing = set.intersection(
        *({code for code in codes if means_missing(code)} for codes in cells)
    )
    others = {code for codes in cells for code in codes if not means_missing(code)}
    return tuple(sorted(missing | others))


def _substance_flags(
    df_flags: pd.DataFrame, substance_of_column: dict[str, str]
) -> tuple[pd.DataFrame, list[str], dict[str, set[int]]]:
    """The flags of each substance (`_merged_codes` of its variables), the
    substances whose variables have different flags (other than "missing"), and
    the codes meaning missing that only some variables of a substance have,
    not kept (but 999, the code of any missing value: ebas-io adds it)."""
    columns_of: dict[str, list[str]] = {}
    for column, substance in substance_of_column.items():
        columns_of.setdefault(substance, []).append(column)
    normalized_of: dict[Any, tuple[int, ...]] = {}

    def normalized(codes) -> tuple[int, ...]:
        key = tuple(codes) if isinstance(codes, list) else codes
        result = normalized_of.get(key)
        if result is None:
            result = normalized_of[key] = tuple(sorted(set(codes or ())))
        return result

    merged_flags = {}
    differing = []
    dropped: dict[str, set[int]] = {}
    for substance, columns in columns_of.items():
        cells = [list(map(normalized, df_flags[column])) for column in columns]
        merged_of: dict[tuple, tuple[int, ...]] = {}
        merged = []
        differ = False
        for row in zip(*cells):
            codes = merged_of.get(row)
            if codes is None:
                codes = merged_of[row] = _merged_codes(row)
                kept = {
                    tuple(code for code in cell if not means_missing(code))
                    for cell in row
                }
                differ = differ or len(kept) > 1
                lost = {
                    code
                    for cell in row
                    for code in cell
                    if means_missing(code) and code != MISSING_FLAG
                }.difference(codes)
                if lost:
                    dropped.setdefault(substance, set()).update(lost)
            merged.append(codes)
        merged_flags[substance] = merged
        if differ:
            differing.append(substance)
    return (
        pd.DataFrame(merged_flags, index=df_flags.index, dtype=object),
        differing,
        dropped,
    )


def _row_flags_apply_to_dataset(
    variables: list[DatasetVariable], stored: list[DatasetVariable]
) -> bool:
    """Whether the flags a file gives all its substances at a time can be stored
    for the whole rows of the dataset (substance NULL: all its substances): the
    file must have all the variables of the dataset, and more than one substance
    (the flags of a single one are not the instrument's)."""
    keys = {variable_key(variable) for variable in variables}
    substances = {variable.substance for variable in variables}
    return len(substances) > 1 and all(
        variable_key(variable) in keys for variable in stored
    )


def _move_instrument_flags(
    row_flags: pd.Series, column_flags: pd.DataFrame
) -> tuple[pd.Series, pd.DataFrame]:
    """The flags of the `instrument` substance moved to the whole rows, but
    those meaning missing (a missing pressure doesn't make the row missing).
    The other substances don't keep the codes of their row."""
    if INSTRUMENT_SUBSTANCE not in column_flags.columns:
        return row_flags, column_flags
    split_of: dict[tuple, tuple[tuple[int, ...], tuple[int, ...]]] = {}
    rows = []
    instrument = []
    for row_codes, codes in zip(row_flags, column_flags[INSTRUMENT_SUBSTANCE]):
        key = (tuple(row_codes), tuple(codes))
        split = split_of.get(key)
        if split is None:
            moved = {code for code in codes if not means_missing(code)}
            split = split_of[key] = (
                tuple(sorted(moved.union(row_codes))),
                tuple(code for code in codes if code not in moved),
            )
        rows.append(split[0])
        instrument.append(split[1])
    column_flags = column_flags.copy()
    column_flags[INSTRUMENT_SUBSTANCE] = pd.Series(
        instrument, index=column_flags.index, dtype=object
    )
    without_of: dict[tuple, tuple[int, ...]] = {}
    for substance in column_flags.columns:
        if substance == INSTRUMENT_SUBSTANCE:
            continue
        cells = []
        for row_codes, codes in zip(rows, column_flags[substance]):
            key = (row_codes, tuple(codes))
            without = without_of.get(key)
            if without is None:
                without = without_of[key] = tuple(
                    code for code in codes if code not in row_codes
                )
            cells.append(without)
        column_flags[substance] = pd.Series(cells, index=column_flags.index, dtype=object)
    return pd.Series(rows, index=row_flags.index, dtype=object), column_flags


@dataclass
class GenericFile:
    """A NAS file of another instrument than a gas chromatograph, as the app
    stores it."""

    # Data: a (substance, variable) column per NAS variable and the time columns
    df: pd.DataFrame
    # EBAS flag codes of each substance, without the codes of the whole rows
    column_flags: pd.DataFrame
    # EBAS flag codes for all the substances of a row (see the module)
    row_flags: pd.Series
    variables: list[DatasetVariable]
    # For the user: how the flags were stored, when not as in the file
    notes: list[str] = field(default_factory=list)

    @property
    def columns(self) -> list[tuple[str, str]]:
        """The (substance, variable) column of each variable of the file, in order."""
        return [(variable.substance, variable.variable) for variable in self.variables]

    @property
    def substances(self) -> list[str]:
        """The substances of the file, in the order of their first variable."""
        return list(dict.fromkeys(variable.substance for variable in self.variables))


def read_generic_file(
    nas: EbasNasaAmes, stored: list[DatasetVariable] | None = None
) -> GenericFile:
    """Read a NAS file for the app: names its variables (`name_variables`, from
    the `stored` variables of the dataset it goes into) and stores their flags
    per substance and per row (see the module)."""
    stored = stored or []
    df, df_flags, nas_columns = nas_to_dataframe(nas)
    columns = list(nas_columns.values())
    variables = _file_variables(nas, columns)
    name_variables(variables, stored)

    substance_flags, differing, dropped = _substance_flags(
        df_flags,
        {
            column.name: variable.substance
            for column, variable in zip(columns, variables)
        },
    )
    if _row_flags_apply_to_dataset(variables, stored):
        row_flags, column_flags = split_row_flags(substance_flags)
    else:
        row_flags = pd.Series([()] * len(df_flags), index=df_flags.index, dtype=object)
        column_flags = substance_flags
    row_flags, column_flags = _move_instrument_flags(row_flags, column_flags)

    notes = []
    if differing:
        notes.append(
            "The variables of "
            + ", ".join(differing)
            + " have different flags in the file: each has the flags of all"
        )
    for substance, codes in dropped.items():
        notes.append(
            f"Flags meaning missing ({', '.join(map(str, sorted(codes)))}) of only "
            f"some variables of {substance} were not kept: their values stay missing"
        )

    data = {
        (variable.substance, variable.variable): df[(column.name, VALUE)]
        for column, variable in zip(columns, variables)
    }
    data[("-", "datetime_start")] = df[("-", "start_datetime")]
    data[("-", "datetime_end")] = df[("-", "end_datetime")]
    return GenericFile(
        df=pd.DataFrame(data, index=df.index),
        column_flags=column_flags,
        row_flags=row_flags,
        variables=variables,
        notes=notes,
    )



def check_generic_columns(df: pd.DataFrame, variables: list[DatasetVariable]) -> None:
    """Raise ValueError if the data columns of a generic dataset (`df` of
    `dataset_storage.read_dataset`) and its stored variables don't match (a
    dataset imported before the variables were stored)."""
    data_columns = {
        column
        for column in df.columns
        if column[0] != "-" and column[1] != "flag"
    }
    stored = {(variable.substance, variable.variable) for variable in variables}
    unknown = sorted(data_columns - stored)
    without_data = sorted(stored - data_columns)
    if unknown or without_data:
        raise ValueError(
            "The data columns and the variables of the dataset don't match "
            "(remove the dataset and import its NAS files again): "
            + ", ".join(
                [f"{s}.{v} has no variable" for s, v in unknown]
                + [f"{s}.{v} has no data" for s, v in without_data]
            )
        )


def set_generic_dataframe(
    nas: EbasNasaAmes,
    df: pd.DataFrame,
    df_flags: pd.DataFrame,
    variables: list[DatasetVariable],
) -> list[tuple[str, str]]:
    """Put the data of a generic dataset into `nas` (whose global metadata is
    set), a NAS variable per stored variable, in their order (avoca
    `set_dataframe_generic`), each with the flags of its substance.

    `df`, `df_flags`: as `dataset_storage.read_dataset` gives them for the
    export. Returns the (substance, variable) column of each NAS variable, for
    their metadata (`nas_metadata.apply_metadata`). Raises ValueError if data
    columns and variables don't match (`check_generic_columns`).
    """
    check_generic_columns(df, variables)
    columns: dict[str, NasColumn] = {}
    data = {}
    flags = {}
    for variable in variables:
        name = _column(variable)
        columns[name] = NasColumn(
            name=name,
            title=variable.title,
            comp_name=variable.comp_name,
            unit=variable.unit,
            characteristics=json.loads(variable.characteristics),
        )
        data[(name, VALUE)] = df[(variable.substance, variable.variable)]
        flags[name] = df_flags[variable.substance]
    data[("-", "start_datetime")] = df[("-", "datetime_start")]
    data[("-", "end_datetime")] = df[("-", "datetime_end")]

    metadatas = set_dataframe_generic(
        nas,
        pd.DataFrame(data, index=df.index),
        columns,
        ebas_flags=pd.DataFrame(flags, index=df.index, dtype=object),
    )
    # What tells the variables apart, also when not stored as their metadata
    for variable in variables:
        metadata = metadatas[_column(variable)]
        for key in ("matrix", "statistics"):
            value = getattr(variable, key)
            if value and value != nas.metadata.get(key):
                metadata[key] = value
    return [(variable.substance, variable.variable) for variable in variables]
