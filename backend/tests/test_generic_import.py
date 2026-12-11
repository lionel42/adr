"""Import of NAS files of instruments other than gas chromatographs (generic
datasets: variables grouped by wavelength, else by matrix), with the AE33
aethalometer test file (simulated data, 120 minutes, 79 variables; flags 659 and
640 at minutes 9 and 10 for all the variables, in one flag column)."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from ..dataset_storage import remove_dataset
from ..generic_nas import name_variables, variable_label
from ..models import (
    GENERIC_DATA_TYPE,
    Dataset,
    DatasetMetadata,
    DatasetVariable,
)

AE33_FILE = Path(__file__).parent / "test_files" / "AE33_aerosol_lev0.nas"
START = pd.Timestamp("2026-11-01 00:00", tz="UTC")
AE33_SUBSTANCES = [
    "instrument",
    "370nm",
    "470nm",
    "525nm",
    "590nm",
    "660nm",
    "880nm",
    "950nm",
    "aerosol",
]
# The variables of each wavelength
WAVELENGTH_VARIABLES = [
    "attenuation_coefficient_filter-spot-1",
    "attenuation_coefficient_filter-spot-2",
    "equivalent_black_carbon",
    "equivalent_black_carbon_filter-spot-1",
    "equivalent_black_carbon_filter-spot-2",
    "filter_loading_compensation_parameter",
    "reference_beam_signal",
    "sensing_beam_signal_filter-spot-1",
    "sensing_beam_signal_filter-spot-2",
]


def _import_nas(client: TestClient, content: bytes) -> dict:
    return client.post(
        "/Import/ImportNas",
        files={"nasFile": (AE33_FILE.name, content, "text/plain")},
    ).json()


def _import_ae33(client: TestClient, session: Session, content: bytes | None = None):
    response = _import_nas(client, content or AE33_FILE.read_bytes())
    assert response["success"] is True, response
    return session.exec(select(Dataset)).one()


def _epoch(minute: int) -> int:
    return int((START + pd.Timedelta(minutes=minute)).timestamp())


def _flag_rows(session: Session, dataset_id: int) -> list[tuple]:
    df = pd.read_sql_table(f"flags_{dataset_id}", con=session.get_bind())
    return sorted(
        (
            "*" if pd.isna(row.substance) else row.substance,
            int(row.dt_start),
            int(row.flag),
        )
        for row in df.itertuples()
    )


def _variables(
    session: Session, dataset_id: int
) -> dict[tuple[str, str], DatasetVariable]:
    return {
        (variable.substance, variable.variable): variable
        for variable in session.exec(
            select(DatasetVariable).where(DatasetVariable.dataset_id == dataset_id)
        )
    }


def test_import_ae33(admin_client: TestClient, session: Session):
    dataset = _import_ae33(admin_client, session)
    assert dataset.data_type == GENERIC_DATA_TYPE

    data = pd.read_sql_table(dataset.table_name, con=session.get_bind())
    assert len(data) == 120
    columns = [name for name in data.columns if "." in name]
    assert len(columns) == 79
    for wavelength in AE33_SUBSTANCES[1:8]:
        assert sorted(
            name.split(".")[1] for name in columns if name.startswith(f"{wavelength}.")
        ) == WAVELENGTH_VARIABLES
    first = data.sort_values("dt_start").iloc[0]
    assert first["instrument.filter_number"] == 731
    assert first["370nm.equivalent_black_carbon"] == pytest.approx(0.013)
    assert "aerosol.biomass_burning_aerosol_fraction" in columns
    assert sorted(substance.name for substance in dataset.substances) == sorted(
        AE33_SUBSTANCES
    )


def test_import_ae33_row_flags(admin_client: TestClient, session: Session):
    """The flags of the shared flag column: once per point, for all variables."""
    dataset = _import_ae33(admin_client, session)
    assert _flag_rows(session, dataset.id) == [
        ("*", _epoch(9), 659),
        ("*", _epoch(10), 640),
    ]


def test_import_ae33_variables(admin_client: TestClient, session: Session):
    dataset = _import_ae33(admin_client, session)
    variables = _variables(session, dataset.id)
    assert len(variables) == 79

    spot = variables[("370nm", "equivalent_black_carbon_filter-spot-1")]
    assert spot.title == "ebc_w1_sp1"
    assert spot.comp_name == "equivalent_black_carbon"
    assert spot.unit == "ug/m3"
    assert json.loads(spot.characteristics) == {
        "Wavelength": 370.0,
        "Location": "filter spot 1",
    }
    # The statistics and matrix of the file apply to the variables
    assert spot.matrix == "aerosol"
    assert variables[("instrument", "filter_number")].matrix == "instrument"
    assert [
        (v.substance, v.variable)
        for v in sorted(variables.values(), key=lambda v: v.position)
    ][:2] == [("instrument", "filter_number"), ("instrument", "flow_rate_filter-spot-1")]
    assert {name for substance, name in variables if substance == "instrument"} == {
        "filter_number",
        "flow_rate_filter-spot-1",
        "flow_rate_filter-spot-2",
        "flow_rate_total-sample-flow",
        "pressure",
        "relative_humidity",
        "status_controller",
        "status_detector",
        "status_light-source",
        "status_overall-instrument-status",
        "status_valves",
        "temperature_LED-board",
        "temperature_control-board",
        "temperature_instrument-internal",
        "temperature_power-supply-board",
    }


def test_import_ae33_metadata_of_the_variables(
    admin_client: TestClient, session: Session
):
    """Metadata of the variables, also the keys of level 0 only."""
    dataset = _import_ae33(admin_client, session)
    metadata = {
        (row.substance, row.variable, row.key): row.value
        for row in session.exec(
            select(DatasetMetadata).where(DatasetMetadata.dataset_id == dataset.id)
        )
    }
    spot = ("370nm", "equivalent_black_carbon_filter-spot-1")
    assert metadata[(*spot, "mass_abs_cross_section")] == "18.47 m2/g"
    assert metadata[(*spot, "filter_area")] == "0.785 cm2"
    assert metadata[(*spot, "uncertainty")] == "100.0 %"


def test_reimport_ae33_changes_nothing(admin_client: TestClient, session: Session):
    dataset = _import_ae33(admin_client, session)
    flags = _flag_rows(session, dataset.id)
    variables = _variables(session, dataset.id)
    _import_ae33(admin_client, session)
    assert _flag_rows(session, dataset.id) == flags
    assert _variables(session, dataset.id).keys() == variables.keys()


def test_reimport_recognises_variables_with_another_title(
    admin_client: TestClient, session: Session
):
    """Titles are free text: a variable keeps its column when the next file
    calls it otherwise (same component, characteristics...)."""
    content = AE33_FILE.read_bytes()
    dataset = _import_ae33(admin_client, session, content)
    other_titles = content.replace(b" ebc_w1_sp1 ", b" EBC1_1 ")
    assert other_titles != content
    _import_ae33(admin_client, session, other_titles)

    variables = _variables(session, dataset.id)
    assert len(variables) == 79
    assert variables[("370nm", "equivalent_black_carbon_filter-spot-1")].title == (
        "EBC1_1"
    )


def test_gc_and_other_data_not_mixed(admin_client: TestClient, session: Session):
    dataset = _import_ae33(admin_client, session)
    dataset.data_type = None  # as a gas chromatograph dataset
    session.add(dataset)
    session.commit()
    response = _import_nas(admin_client, AE33_FILE.read_bytes())
    assert response["success"] is False
    assert "can't be in one dataset" in response["message"], response


def test_remove_dataset_removes_its_variables(
    admin_client: TestClient, session: Session
):
    dataset = _import_ae33(admin_client, session)
    remove_dataset(session, dataset.id)
    session.commit()
    assert not session.exec(select(DatasetVariable)).all()


def test_qa_tool_shows_generic_columns(admin_client: TestClient, session: Session):
    dataset = _import_ae33(admin_client, session)
    variables = admin_client.get(
        "/QATool/GetVariablesForDataset", params={"dataset_id": dataset.id}
    ).json()
    # The main measurement first, then alphabetically
    assert variables["370nm"][:2] == [
        {"name": "equivalent_black_carbon", "label": "Equivalent black carbon"},
        {
            "name": "attenuation_coefficient_filter-spot-1",
            "label": "Attenuation coefficient, filter spot 1",
        },
    ]
    assert {
        "name": "temperature_LED-board",
        "label": "Temperature, LED board",
    } in variables["instrument"]

    # Without variable: the main measurement
    response = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "370nm"},
    )
    assert response.status_code == 200, response.text
    points = response.json()
    assert len(points) == 120
    assert points[0]["value"] == pytest.approx(0.013)
    # The row flags apply to the wavelength
    assert [flag["value"] for flag in points[9]["flags"]] == [659]


def test_qa_tool_flags_of_the_instrument_for_the_whole_row(
    admin_client: TestClient, session: Session
):
    """An instrument problem invalidates all the measurements of its time."""
    dataset = _import_ae33(admin_client, session)
    time = (START + pd.Timedelta(minutes=30)).strftime("%Y%m%d%H%M%S")
    response = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={
            "pointIds": f"{time}_instrument_{dataset.id};{time}_370nm_{dataset.id}",
            "flag": "652",
        },
    )
    assert response.status_code == 200, response.text
    rows = [row for row in _flag_rows(session, dataset.id) if row[1] == _epoch(30)]
    assert rows == [("*", _epoch(30), 652), ("370nm", _epoch(30), 652)]


def _ae33_file(
    names: list[str] | None = None,
    flags: dict[tuple[int, str], tuple[int, ...]] | None = None,
    missing: list[tuple[int, str]] = (),
) -> bytes:
    """The AE33 test file with only the variables of `names` (titles, default
    all), the `flags` of some points ({(minute, title): codes}) and some values
    `missing`."""
    from avoca.bindings.ebas_generic import VALUE, nas_to_dataframe
    from avoca.testing.nas import write_and_read
    from ebas.io.file.nasa_ames import EbasNasaAmes

    nas = EbasNasaAmes()
    nas.read(str(AE33_FILE))
    df, df_flags, columns = nas_to_dataframe(nas)
    names = names or list(columns)
    df = df.copy()
    df_flags = df_flags.copy()
    for (minute, name), codes in (flags or {}).items():
        df_flags.at[minute, name] = codes
    for minute, name in missing:
        df.at[minute, (name, VALUE)] = np.nan
    text, _ = write_and_read(
        nas, df, {name: columns[name] for name in names}, ebas_flags=df_flags[names]
    )
    return text.encode()


def test_row_flags_of_a_file_without_all_the_variables(
    admin_client: TestClient, session: Session
):
    """A file without all the variables of the dataset: its flags common to
    its variables stay theirs, not the whole row's."""
    dataset = _import_ae33(admin_client, session)
    names = ["ebc_w1", "ebc_w2"]
    content = _ae33_file(names, {(20, name): (652,) for name in names})
    _import_ae33(admin_client, session, content)
    rows = [row for row in _flag_rows(session, dataset.id) if row[1] == _epoch(20)]
    assert rows == [("370nm", _epoch(20), 652), ("470nm", _epoch(20), 652)]


def test_flags_of_one_variable_apply_to_its_wavelength(
    admin_client: TestClient, session: Session
):
    """Flags are per substance: the variables of a wavelength share theirs (the
    import says so)."""
    content = _ae33_file(flags={(20, "ebc_w1_sp1"): (652,), (21, "ebc_w2"): (659,)})
    response = _import_nas(admin_client, content)
    assert response["success"] is True, response
    assert "370nm, 470nm have different flags" in response["message"]
    dataset = session.exec(select(Dataset)).one()
    rows = [
        row
        for row in _flag_rows(session, dataset.id)
        if row[1] in (_epoch(20), _epoch(21))
    ]
    assert rows == [("370nm", _epoch(20), 652), ("470nm", _epoch(21), 659)]


def test_a_missing_variable_doesnt_make_its_wavelength_missing(
    admin_client: TestClient, session: Session
):
    """Flags meaning missing (999 added by ebas-io) only when all the variables
    of the wavelength are missing."""
    content = _ae33_file(
        missing=[(20, "ebc_w1_sp1")]
        + [(21, name) for name in ("ebc_w2", "ebc_w2_sp1", "ebc_w2_sp2")]
        + [
            (21, f"{name}_w2{suffix}")
            for name, suffix in [
                ("attn", "_sp1"),
                ("attn", "_sp2"),
                ("comp", ""),
                ("sens", "_ref"),
                ("sens", "_sp1"),
                ("sens", "_sp2"),
            ]
        ]
    )
    response = _import_nas(admin_client, content)
    assert response["success"] is True, response
    assert "different flags" not in response["message"]
    dataset = session.exec(select(Dataset)).one()
    rows = [
        row
        for row in _flag_rows(session, dataset.id)
        if row[1] in (_epoch(20), _epoch(21))
    ]
    assert rows == [("470nm", _epoch(21), 999)]


def test_a_missing_reason_of_one_variable_is_reported(
    admin_client: TestClient, session: Session
):
    """980 (missing, calibration) on one variable of a wavelength: not kept for
    the wavelength (its other values are there), said in the import message."""
    content = _ae33_file(flags={(20, "ebc_w1_sp1"): (980,)})
    response = _import_nas(admin_client, content)
    assert response["success"] is True, response
    assert "Flags meaning missing (980) of only some variables of 370nm" in (
        response["message"]
    )
    dataset = session.exec(select(Dataset)).one()
    assert not [
        row for row in _flag_rows(session, dataset.id) if row[1] == _epoch(20)
    ]


def test_instrument_flags_of_a_file_without_all_the_variables(
    admin_client: TestClient, session: Session
):
    """The flags of the instrument go to the whole row, not also to the
    substances of the file."""
    dataset = _import_ae33(admin_client, session)
    names = ["ebc_w1", "ebc_w2", "status_det"]
    content = _ae33_file(names, {(20, name): (652,) for name in names})
    _import_ae33(admin_client, session, content)
    rows = [row for row in _flag_rows(session, dataset.id) if row[1] == _epoch(20)]
    assert rows == [("*", _epoch(20), 652)]


def test_flags_of_the_instrument_variables_apply_to_the_whole_row(
    admin_client: TestClient, session: Session
):
    """An instrument problem flags all the substances; a missing instrument
    value doesn't make the row missing (nor the other instrument values)."""
    content = _ae33_file(
        flags={(20, "status_det"): (659,)}, missing=[(21, "ref_pres")]
    )
    dataset = _import_ae33(admin_client, session, content)
    rows = [
        row
        for row in _flag_rows(session, dataset.id)
        if row[1] in (_epoch(20), _epoch(21))
    ]
    assert rows == [("*", _epoch(20), 659)]


def _variable(
    comp_name: str = "c",
    title: str | None = None,
    statistics: str | None = "arithmetic mean",
    matrix: str | None = "aerosol",
    **characteristics,
):
    return DatasetVariable(
        substance="",
        variable="",
        comp_name=comp_name,
        title=title,
        statistics=statistics,
        matrix=matrix,
        characteristics=json.dumps(characteristics, sort_keys=True),
    )


def _columns(variables: list[DatasetVariable]) -> list[tuple[str, str]]:
    return [(variable.substance, variable.variable) for variable in variables]


def test_name_variables_groups_by_wavelength_else_matrix():
    variables = [
        _variable("ebc", Wavelength=370.0),
        _variable("ebc", Wavelength=370.0, Location="filter spot 1"),
        _variable("k", Wavelength=370.0),
        _variable("ebc", Wavelength=532.5),
        _variable("flow_rate", matrix="instrument", Location="total sample flow"),
        _variable("flow_rate", matrix="instrument", Location="filter spot 1"),
        _variable("pressure", matrix="instrument", Location="instrument internal"),
        _variable("fraction", matrix="pm10_pm1"),
    ]
    name_variables(variables, [])
    assert _columns(variables) == [
        ("370nm", "ebc"),
        ("370nm", "ebc_filter-spot-1"),
        ("370nm", "k"),
        ("532.5nm", "ebc"),
        ("instrument", "flow_rate_total-sample-flow"),
        ("instrument", "flow_rate_filter-spot-1"),
        # Alone with its component: no location
        ("instrument", "pressure"),
        ("pm10-pm1", "fraction"),
    ]


def test_name_variables_groups_only_equal_wavelengths():
    variables = [_variable("abs", Wavelength=520.0), _variable("abs", Wavelength=525.0)]
    name_variables(variables, [])
    assert _columns(variables) == [("520nm", "abs"), ("525nm", "abs")]


def test_name_variables_statistics_and_matrix_when_needed():
    variables = [
        _variable("abs", Wavelength=470.0),
        _variable("abs", statistics="percentile:84.13", Wavelength=470.0),
        _variable("abs", matrix="pm1", Wavelength=470.0),
    ]
    name_variables(variables, [])
    assert _columns(variables) == [
        ("470nm", "abs_aerosol"),
        ("470nm", "abs_percentile-84-13_aerosol"),
        ("470nm", "abs_pm1"),
    ]
    assert variable_label(variables[1]) == "Abs, percentile:84.13, aerosol"


def test_name_variables_negative_and_text_values():
    variables = [
        _variable("t", Wavelength=370.0, Offset=-10.0),
        _variable("t", Wavelength=370.0, Offset=10.0),
        _variable("t", Wavelength=370.0, Offset="inlet 1-2"),
        _variable("t", Wavelength="370_a"),
    ]
    name_variables(variables, [])
    assert _columns(variables) == [
        ("370nm", "t_minus10"),
        ("370nm", "t_10"),
        ("370nm", "t_inlet-1-2"),
        ("370-anm", "t"),
    ]
    assert [variable_label(variable) for variable in variables[:3]] == [
        "T, -10",
        "T, 10",
        "T, inlet 1-2",
    ]


def test_name_variables_keeps_the_stored_columns():
    """Recognised by what they are, not by their title nor their position."""
    stored = [_variable("ebc", Wavelength=370.0)]
    stored[0].substance, stored[0].variable = "370nm", "old_name"
    variables = [
        _variable("ebc", title="new title", Wavelength=470.0),
        _variable("ebc", title="other title", Wavelength=370.0),
    ]
    name_variables(variables, stored)
    assert _columns(variables) == [("470nm", "ebc"), ("370nm", "old_name")]


def test_name_variables_new_variable_next_to_a_stored_one():
    """The stored variable keeps its column, the new one is told apart from it."""
    stored = [_variable("ebc", Wavelength=370.0)]
    stored[0].substance, stored[0].variable = "370nm", "ebc"
    variables = [_variable("ebc", Wavelength=370.0, Location="filter spot 1")]
    name_variables(variables, stored)
    assert _columns(variables) == [("370nm", "ebc_filter-spot-1")]


def test_name_variables_refuses_variables_not_told_apart():
    with pytest.raises(ValueError, match="can't be told apart"):
        name_variables(
            [_variable(title="a", Wavelength=1.0), _variable(title="b", Wavelength=1.0)],
            [],
        )


def test_name_variables_refuses_a_taken_column():
    """A stored variable named when it was alone, a new one without location."""
    stored = [_variable("ebc", Wavelength=370.0, Location="filter spot 1")]
    stored[0].substance, stored[0].variable = "370nm", "ebc"
    with pytest.raises(ValueError, match="has the column name of another variable"):
        name_variables([_variable("ebc", Wavelength=370.0)], stored)


def test_name_variables_refuses_a_column_differing_only_by_case():
    stored = [_variable("ebc", Wavelength=370.0, Location="a")]
    stored[0].substance, stored[0].variable = "370nm", "EBC"
    with pytest.raises(ValueError, match="the case aside"):
        name_variables([_variable("ebc", Wavelength=370.0)], stored)


def _export_nas(client: TestClient, dataset_id: int) -> str:
    response = client.get("/ExportData/ExportNASAAMES", params={"dataset_id": dataset_id})
    assert response.status_code == 200, response.text
    return response.text


def _read(text: str):
    from io import StringIO

    from ebas.io.file.nasa_ames import EbasNasaAmes

    nas = EbasNasaAmes()
    nas.read(StringIO(text))
    return nas


def _persons(nas, role: str) -> list[tuple]:
    return [(p.PS_LAST_NAME, p.PS_FIRST_NAME) for p in nas.metadata[role]]


def test_nas_export_writes_the_file_back(admin_client: TestClient, session: Session):
    """Import, export: the same variables (metadata, characteristics), values,
    flags and times."""
    from avoca.testing.nas import assert_same_file_content

    dataset = _import_ae33(admin_client, session)
    exported = _read(_export_nas(admin_client, dataset.id))
    original = _read(AE33_FILE.read_text())

    # The test file has its person twice as originator and submitter: once in
    # the app
    for role in ("originator", "submitter"):
        assert _persons(exported, role) == [("Simulated", "Data")]
        assert set(_persons(original, role)) == {("Simulated", "Data")}
        exported.metadata[role] = original.metadata[role]
    # The time the file is written
    exported.metadata["creation_time"] = original.metadata["creation_time"]
    assert_same_file_content(original, exported)


def test_nas_export_with_flags_of_the_qa_tool(
    admin_client: TestClient, session: Session
):
    """A flag of a wavelength goes to all its variables, a flag of the
    instrument to all the variables (one flag column when they are the same)."""
    from avoca.bindings.ebas_generic import nas_to_dataframe

    dataset = _import_ae33(admin_client, session)
    for minute, substance, flag in [(30, "370nm", 652), (31, "instrument", 659)]:
        time = (START + pd.Timedelta(minutes=minute)).strftime("%Y%m%d%H%M%S")
        response = admin_client.post(
            "/QATool/SetFlagsOnPoints",
            data={"pointIds": f"{time}_{substance}_{dataset.id}", "flag": flag},
        ).json()
        assert response["success"] is True, response

    _, flags, columns = nas_to_dataframe(_read(_export_nas(admin_client, dataset.id)))
    wavelength_370 = {
        name
        for name, column in columns.items()
        if column.characteristics.get("Wavelength") == 370.0
    }
    assert len(wavelength_370) == 9
    for name in columns:
        assert flags.at[30, name] == ((652,) if name in wavelength_370 else ())
        assert flags.at[31, name] == (659,)
        assert flags.at[9, name] == (659,)


def test_qa_tool_missing_flag_of_the_instrument_only_for_the_instrument(
    admin_client: TestClient, session: Session
):
    """A flag meaning missing set on the instrument stays on it (a missing
    pressure doesn't make the row missing), also in the export."""
    from avoca.bindings.ebas_generic import nas_to_dataframe

    dataset = _import_ae33(admin_client, session)
    time = (START + pd.Timedelta(minutes=32)).strftime("%Y%m%d%H%M%S")
    response = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": f"{time}_instrument_{dataset.id}", "flag": 980},
    ).json()
    assert response["success"] is True, response
    rows = [row for row in _flag_rows(session, dataset.id) if row[1] == _epoch(32)]
    assert rows == [("instrument", _epoch(32), 980)]

    df, flags, columns = nas_to_dataframe(_read(_export_nas(admin_client, dataset.id)))
    instrument = {
        variable.title
        for variable in _variables(session, dataset.id).values()
        if variable.substance == "instrument"
    }
    assert instrument
    for name in columns:
        if name in instrument:
            assert flags.at[32, name] == (980,)
        else:
            assert flags.at[32, name] == ()
            assert not pd.isna(df.at[32, (name, "value")])


def test_nas_export_of_the_matrix_and_statistics_of_a_variable(
    admin_client: TestClient, session: Session
):
    """The matrix and statistics of a variable, differing from the global ones,
    are written with it."""
    dataset = _import_ae33(admin_client, session)
    variable = _variables(session, dataset.id)[("370nm", "equivalent_black_carbon")]
    variable.matrix = "pm10"
    variable.statistics = "percentile:84.13"
    session.add(variable)
    session.commit()

    from avoca.bindings.ebas_generic import nas_to_dataframe

    nas = _read(_export_nas(admin_client, dataset.id))
    assert nas.metadata.matrix == "aerosol"
    assert nas.metadata.statistics == "arithmetic mean"
    _, _, columns = nas_to_dataframe(nas)
    written = {
        (column.metadata.get("matrix"), column.metadata.get("statistics"))
        for column in columns.values()
        if column.comp_name == variable.comp_name
        and column.characteristics == json.loads(variable.characteristics)
    }
    assert written == {("pm10", "percentile:84.13")}


def test_matrix_of_a_generic_dataset_not_changed(
    admin_client: TestClient, session: Session
):
    """The matrix of the variables is set by the files: refused."""
    dataset = _import_ae33(admin_client, session)
    values = [
        {"substance": row.substance, "variable": row.variable, "key": row.key, "value": row.value}
        for row in session.exec(
            select(DatasetMetadata).where(DatasetMetadata.dataset_id == dataset.id)
        )
    ]

    def save(values):
        return admin_client.post(
            "/Manage/SaveDatasetMetadata",
            json={"dataset_id": dataset.id, "values": values, "qa_blocks": []},
        )

    response = save(values)
    assert response.status_code == 200, response.text
    index = next(
        i for i, value in enumerate(values) if value["key"] == "matrix" and not value["substance"]
    )
    changed = [dict(value) for value in values]
    changed[index]["value"] = "pm10"
    response = save(changed)
    assert response.status_code == 400
    assert [error["index"] for error in response.json()["errors"]] == [index]
    response = save([value for value in values if value["key"] != "matrix"])
    assert response.status_code == 400
    assert "nor removed" in response.json()["message"]


def test_nas_export_with_too_many_flags(admin_client: TestClient, session: Session):
    """Refused for the flags, not for the metadata."""
    dataset = _import_ae33(admin_client, session)
    time = (START + pd.Timedelta(minutes=9)).strftime("%Y%m%d%H%M%S")
    for flag in (652, 653, 654, 655, 656):
        admin_client.post(
            "/QATool/SetFlagsOnPoints",
            data={"pointIds": f"{time}_370nm_{dataset.id}", "flag": flag},
        )
    response = admin_client.get(
        "/ExportData/ExportNASAAMES", params={"dataset_id": dataset.id}
    )
    assert response.status_code == 400
    assert "metadata" not in response.json()["message"]


def test_nas_export_of_a_dataset_without_data(
    admin_client: TestClient, session: Session
):
    from sqlalchemy import text

    dataset = _import_ae33(admin_client, session)
    session.exec(text(f"DELETE FROM {dataset.table_name}"))
    session.commit()
    response = admin_client.get(
        "/ExportData/ExportNASAAMES", params={"dataset_id": dataset.id}
    )
    assert response.status_code == 400
    assert response.json()["message"] == "The dataset has no data to export"


def test_nas_export_imported_again_changes_nothing(
    admin_client: TestClient, session: Session
):
    """The exported file goes back into its dataset (same station, dates):
    same data, flags and variables."""
    dataset = _import_ae33(admin_client, session)
    time = (START + pd.Timedelta(minutes=30)).strftime("%Y%m%d%H%M%S")
    admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": f"{time}_370nm_{dataset.id}", "flag": 652},
    )
    data = pd.read_sql_table(dataset.table_name, con=session.get_bind())
    flags = _flag_rows(session, dataset.id)
    variables = {
        key: (v.comp_name, v.title, v.unit, v.statistics, v.matrix, v.characteristics)
        for key, v in _variables(session, dataset.id).items()
    }

    exported = _export_nas(admin_client, dataset.id)
    assert _import_ae33(admin_client, session, exported.encode()).id == dataset.id

    session.expire_all()
    again = pd.read_sql_table(dataset.table_name, con=session.get_bind())
    pd.testing.assert_frame_equal(
        again.sort_values("dt_start", ignore_index=True)[data.columns],
        data.sort_values("dt_start", ignore_index=True),
    )
    assert _flag_rows(session, dataset.id) == flags
    assert {
        key: (v.comp_name, v.title, v.unit, v.statistics, v.matrix, v.characteristics)
        for key, v in _variables(session, dataset.id).items()
    } == variables


def test_nas_export_of_variables_not_stored(admin_client: TestClient, session: Session):
    """A data column without its variable (imported before they were stored):
    refused with a message."""
    dataset = _import_ae33(admin_client, session)
    for variable in session.exec(
        select(DatasetVariable).where(DatasetVariable.substance == "aerosol")
    ):
        session.delete(variable)
    session.commit()
    response = admin_client.get(
        "/ExportData/ExportNASAAMES", params={"dataset_id": dataset.id}
    )
    assert response.status_code == 400
    assert "aerosol.biomass_burning_aerosol_fraction has no variable" in (
        response.json()["message"]
    )


def test_csv_export_of_a_generic_dataset(admin_client: TestClient, session: Session):
    dataset = _import_ae33(admin_client, session)
    response = admin_client.get(
        "/ExportData/ExportCSV", params={"dataset_id": dataset.id}
    )
    assert response.status_code == 200, response.text
    lines = [line for line in response.text.splitlines() if not line.startswith("#")]
    header = lines[0].split(";")
    name = "370nm.equivalent_black_carbon"
    assert f"{name}-Value" in header and f"{name}-Flag" in header
    assert len([column for column in header if column.endswith("-Value")]) == 79
    first = dict(zip(header, lines[1].split(";")))
    assert float(first[f"{name}-Value"]) == pytest.approx(0.013)
    flagged = dict(zip(header, lines[10].split(";")))
    assert flagged[f"{name}-Flag"] == "659"
    assert flagged["instrument.pressure-Flag"] == "659"


def test_csv_import_into_a_generic_dataset_refused(
    admin_client: TestClient, session: Session
):
    dataset = _import_ae33(admin_client, session)
    exported = admin_client.get(
        "/ExportData/ExportCSV", params={"dataset_id": dataset.id}
    )
    # The CSV file names the dataset by dates: the revision at midnight
    dataset.revision = dataset.revision.replace(hour=0, minute=0, second=0)
    session.add(dataset)
    session.commit()
    file_name = "CH0001G_20261101_20261203.csv"  # station_start_revision
    response = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": (file_name, exported.content, "text/csv")},
        data={"dateFormat": "%d.%m.%Y %H:%M:%S"},
    ).json()
    assert response["success"] is False
    assert "import its NAS files" in response["message"], response
