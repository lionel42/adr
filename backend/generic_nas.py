"""NAS files of instruments other than gas chromatographs (avoca
`NasDataType.GENERIC`): one data column per NAS variable.

A variable is stored as the column "<name>.value" (`GENERIC_VARIABLE`). Its name
is the title of the variable in the first file imported, with `_` replaced by
`-` (`_` separates the parts of a point id). Titles are free text of each data
provider: a variable is recognised in the next files by what tells it apart
(`VariableKey`: component name, statistics, matrix, characteristics such as the
wavelength), not by its title, and keeps its name.

Flags the file has for all its variables at a time (one shared flag column) are
stored once per point, for all the substances (avoca `split_row_flags`), when the
file has all the variables of the dataset. A file with variables the dataset
doesn't have yet adds them: the row flags stored before apply to them too.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pandas as pd
from avoca.bindings.ebas_generic import (
    VALUE,
    NasColumn,
    nas_to_dataframe,
    split_row_flags,
)
from ebas.io.file.nasa_ames import EbasNasaAmes

from .models import GENERIC_VARIABLE, DatasetVariable

# Variable of the columns in avoca (`nas_to_dataframe`) and in the app
assert GENERIC_VARIABLE == VALUE

NAME_SEPARATOR = "_"
NAME_SEPARATOR_REPLACEMENT = "-"

VariableKey = tuple[str, str | None, str | None, str]


def column_name_of_title(title: str) -> str:
    """Name of the column of a variable titled `title` (`_` is not allowed)."""
    return title.replace(NAME_SEPARATOR, NAME_SEPARATOR_REPLACEMENT)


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


def _file_variables(
    nas: EbasNasaAmes, columns: list[NasColumn]
) -> list[DatasetVariable]:
    """A `DatasetVariable` (without dataset nor name) per variable of the file.
    Statistics and matrix as they apply to the variable (its own, or the file's)."""
    return [
        DatasetVariable(
            substance="",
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
    return ", ".join(parts)


def name_variables(
    variables: list[DatasetVariable], stored: list[DatasetVariable]
) -> None:
    """Set the name (`substance`) of the variables of a file: the name of the
    stored variable they are (same `variable_key`), else from their title.

    Raises ValueError if two variables of the file can't be told apart, or if a
    new variable would get the name of another one.
    """
    by_key: dict[VariableKey, DatasetVariable] = {}
    for variable in variables:
        other = by_key.setdefault(variable_key(variable), variable)
        if other is not variable:
            raise ValueError(
                "Two variables of the file can't be told apart (same component, "
                f"characteristics, statistics and matrix): {_describe(variable)}"
            )

    name_of_key = {variable_key(variable): variable.substance for variable in stored}
    # Column names are case-insensitive (MySQL, SQLite)
    taken = {variable.substance.lower(): variable for variable in stored}
    for variable in variables:
        name = name_of_key.get(variable_key(variable))
        if name is None:
            name = column_name_of_title(variable.title or variable.comp_name)
            other = taken.get(name.lower())
            if other is not None:
                raise ValueError(
                    f"Variable {name} ({_describe(variable)}) has the name of "
                    f"another variable of the dataset, {other.substance} "
                    f"({_describe(other)}), the case aside"
                )
        variable.substance = name
        taken[name.lower()] = variable


def _row_flags_apply_to_dataset(
    variables: list[DatasetVariable], stored: list[DatasetVariable]
) -> bool:
    """Whether the flags a file gives all its variables at a time can be stored
    for the whole rows of the dataset (substance NULL: all its substances): the
    file must have all the variables of the dataset, and more than one (the
    flags of a single variable are not the instrument's)."""
    names = {variable.substance for variable in variables}
    return len(names) > 1 and all(variable.substance in names for variable in stored)


@dataclass
class GenericFile:
    """A NAS file of another instrument than a gas chromatograph, as the app
    stores it."""

    # Data: a (name, "value") column per variable and the time columns
    df: pd.DataFrame
    # EBAS flag codes of each column, without the codes of the whole rows
    column_flags: pd.DataFrame
    # EBAS flag codes the file gives all the variables of a row, stored for the
    # whole row (see `_row_flags_apply_to_dataset`; else in `column_flags`)
    row_flags: pd.Series
    variables: list[DatasetVariable]

    @property
    def columns(self) -> list[tuple[str, str]]:
        """The (substance, variable) column of each variable of the file, in order."""
        return [(variable.substance, GENERIC_VARIABLE) for variable in self.variables]

    @property
    def substances(self) -> list[str]:
        return [variable.substance for variable in self.variables]


def read_generic_file(
    nas: EbasNasaAmes, stored: list[DatasetVariable] | None = None
) -> GenericFile:
    """Read a NAS file for the app: names its variables (`name_variables`, from
    the `stored` variables of the dataset it goes into) and splits its flags."""
    df, df_flags, nas_columns = nas_to_dataframe(nas)
    columns = list(nas_columns.values())
    variables = _file_variables(nas, columns)
    name_variables(variables, stored or [])

    name_of = {
        column.name: variable.substance for column, variable in zip(columns, variables)
    }
    if _row_flags_apply_to_dataset(variables, stored or []):
        row_flags, column_flags = split_row_flags(df_flags)
    else:
        row_flags = pd.Series([()] * len(df_flags), index=df_flags.index, dtype=object)
        column_flags = df_flags
    column_flags = column_flags.rename(columns=name_of)

    data = {
        (name_of[column.name], GENERIC_VARIABLE): df[(column.name, VALUE)]
        for column in columns
    }
    data[("-", "datetime_start")] = df[("-", "start_datetime")]
    data[("-", "datetime_end")] = df[("-", "end_datetime")]
    return GenericFile(
        df=pd.DataFrame(data, index=df.index),
        column_flags=column_flags,
        row_flags=row_flags,
        variables=variables,
    )
