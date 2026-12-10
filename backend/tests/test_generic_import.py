"""Import of NAS files of instruments other than gas chromatographs (generic
datasets: a column per NAS variable), with the AE33 aethalometer test file
(simulated data, 120 minutes, 79 variables; flags 659 and 640 at minutes 9
and 10 for all the variables, in one flag column)."""

import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from ..dataset_storage import remove_dataset
from ..generic_nas import column_name_of_title, name_variables
from ..models import (
    GENERIC_DATA_TYPE,
    Dataset,
    DatasetMetadata,
    DatasetVariable,
)

AE33_FILE = Path(__file__).parent / "test_files" / "AE33_aerosol_lev0.nas"
START = pd.Timestamp("2026-11-01 00:00", tz="UTC")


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


def _variables(session: Session, dataset_id: int) -> dict[str, DatasetVariable]:
    return {
        variable.substance: variable
        for variable in session.exec(
            select(DatasetVariable).where(DatasetVariable.dataset_id == dataset_id)
        )
    }


def test_import_ae33(admin_client: TestClient, session: Session):
    dataset = _import_ae33(admin_client, session)
    assert dataset.data_type == GENERIC_DATA_TYPE

    data = pd.read_sql_table(dataset.table_name, con=session.get_bind())
    assert len(data) == 120
    value_columns = [name for name in data.columns if name.endswith(".value")]
    assert len(value_columns) == 79
    # Named by the titles, without `_`
    assert "ebc-w1-sp1.value" in value_columns
    assert not any("_" in name for name in value_columns)
    first = data.sort_values("dt_start").iloc[0]
    assert first["tape-cnt.value"] == 731
    assert first["ebc-w1.value"] == pytest.approx(0.013)
    assert sorted(substance.name for substance in dataset.substances) == sorted(
        name.removesuffix(".value") for name in value_columns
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

    spot = variables["ebc-w1-sp1"]
    assert spot.title == "ebc_w1_sp1"
    assert spot.comp_name == "equivalent_black_carbon"
    assert spot.unit == "ug/m3"
    assert json.loads(spot.characteristics) == {
        "Wavelength": 370.0,
        "Location": "filter spot 1",
    }
    # The statistics and matrix of the file apply to the variables
    assert spot.matrix == "aerosol"
    assert variables["tape-cnt"].matrix == "instrument"
    assert [v.substance for v in sorted(variables.values(), key=lambda v: v.position)][
        :2
    ] == ["tape-cnt", "flow-1"]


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
    assert metadata[("ebc-w1-sp1", "value", "mass_abs_cross_section")] == "18.47 m2/g"
    assert metadata[("ebc-w1-sp1", "value", "filter_area")] == "0.785 cm2"
    assert metadata[("ebc-w1-sp1", "value", "uncertainty")] == "100.0 %"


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
    """Titles are free text: a variable keeps its name when the next file calls
    it otherwise (same component, characteristics...)."""
    content = AE33_FILE.read_bytes()
    dataset = _import_ae33(admin_client, session, content)
    other_titles = content.replace(b" ebc_w1_sp1 ", b" EBC1_1 ")
    assert other_titles != content
    _import_ae33(admin_client, session, other_titles)

    variables = _variables(session, dataset.id)
    assert len(variables) == 79
    assert "EBC1-1" not in variables
    assert variables["ebc-w1-sp1"].title == "EBC1_1"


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
    assert variables["ebc-w1"] == [{"name": "value", "label": "Value"}]

    # Without variable: the value (no concentration)
    response = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "ebc-w1"},
    )
    assert response.status_code == 200, response.text
    points = response.json()
    assert len(points) == 120
    assert points[0]["value"] == pytest.approx(0.013)
    # The row flags apply to the variable
    assert [flag["value"] for flag in points[9]["flags"]] == [659]


def _variable(title: str | None, comp_name: str = "c", **characteristics):
    return DatasetVariable(
        substance="",
        comp_name=comp_name,
        title=title,
        characteristics=json.dumps(characteristics, sort_keys=True),
    )


def test_name_variables():
    stored = [_variable("old_title", Wavelength=370.0)]
    stored[0].substance = "old-title"
    variables = [
        _variable("new_title", Wavelength=370.0),
        _variable("other_one", Wavelength=520.0),
        _variable(None, comp_name="flow_rate"),
    ]
    name_variables(variables, stored)
    assert [variable.substance for variable in variables] == [
        "old-title",
        "other-one",
        "flow-rate",
    ]


def test_name_variables_refuses_variables_not_told_apart():
    with pytest.raises(ValueError, match="can't be told apart"):
        name_variables(
            [_variable("a", Wavelength=1.0), _variable("b", Wavelength=1.0)], []
        )


def test_name_variables_refuses_a_taken_name():
    stored = [_variable("a_b", Wavelength=1.0)]
    stored[0].substance = "a-b"
    with pytest.raises(ValueError, match="has the name of another variable"):
        name_variables([_variable("a-b", Wavelength=2.0)], stored)


def test_column_name_of_title():
    assert column_name_of_title("ebc_w1_sp1") == "ebc-w1-sp1"


def test_nas_export_not_available_yet(admin_client: TestClient, session: Session):
    """Until the generic export exists: refused with a message, not a crash."""
    dataset = _import_ae33(admin_client, session)
    response = admin_client.get(
        "/ExportData/ExportNASAAMES", params={"dataset_id": dataset.id}
    )
    assert response.status_code == 400
    assert "not available yet" in response.json()["message"]


def _ae33_subset(names: list[str], flag_minute: int, code: int) -> bytes:
    """The AE33 test file with only the variables of `names` (titles), and the
    flag `code` for all of them at `flag_minute`."""
    from avoca.bindings.ebas_generic import nas_to_dataframe
    from avoca.testing.nas import write_and_read
    from ebas.io.file.nasa_ames import EbasNasaAmes

    nas = EbasNasaAmes()
    nas.read(str(AE33_FILE))
    df, df_flags, columns = nas_to_dataframe(nas)
    df_flags = df_flags.copy()
    for name in names:
        df_flags.at[flag_minute, name] = (code,)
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
    _import_ae33(admin_client, session, _ae33_subset(["ebc_w1", "ebc_w2"], 20, 652))
    rows = _flag_rows(session, dataset.id)
    assert ("ebc-w1", _epoch(20), 652) in rows
    assert ("ebc-w2", _epoch(20), 652) in rows
    assert not [row for row in rows if row[1] == _epoch(20) and row[0] == "*"]


def test_csv_export_of_a_generic_dataset(admin_client: TestClient, session: Session):
    dataset = _import_ae33(admin_client, session)
    response = admin_client.get(
        "/ExportData/ExportCSV", params={"dataset_id": dataset.id}
    )
    assert response.status_code == 200, response.text
    lines = [line for line in response.text.splitlines() if not line.startswith("#")]
    header = lines[0].split(";")
    assert "ebc-w1-Value" in header and "ebc-w1-Flag" in header
    first = dict(zip(header, lines[1].split(";")))
    assert float(first["ebc-w1-Value"]) == pytest.approx(0.013)
    flagged = dict(zip(header, lines[10].split(";")))
    assert flagged["ebc-w1-Flag"] == "659"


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


def test_name_variables_refuses_a_name_differing_only_by_case():
    stored = [_variable("ebc1", Wavelength=1.0)]
    stored[0].substance = "ebc1"
    with pytest.raises(ValueError, match="the case aside"):
        name_variables([_variable("EBC1", Wavelength=2.0)], stored)
