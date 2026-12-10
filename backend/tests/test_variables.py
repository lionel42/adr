from io import StringIO
from pathlib import Path

import pandas as pd
from avoca.bindings.ebas import nas_to_avoca
from ebas.io.file.nasa_ames import EbasNasaAmes
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from ..models import Dataset, Institution, Person
from ..routers.export import _concentrations
from .helpers import _import_test_csv

LEV0_FILE = Path(__file__).parent / "test_files" / "new_NMHC_lev0.nas"


def _import_lev0(client: TestClient, session: Session) -> Dataset:
    response = client.post(
        "/Import/ImportNas",
        files={"nasFile": (LEV0_FILE.name, LEV0_FILE.read_bytes(), "text/plain")},
    ).json()
    assert response["success"] is True, response
    return session.exec(select(Dataset)).one()


def _points(client: TestClient, dataset_id: int, substance: str, **params):
    return client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset_id, "substance": substance, **params},
    )


def test_variables_of_a_level0_dataset(admin_client: TestClient, session: Session):
    """A level 0 file has peak areas, retention times... but no concentrations."""
    dataset = _import_lev0(admin_client, session)
    variables = admin_client.get(
        "/QATool/GetVariablesForDataset", params={"dataset_id": dataset.id}
    ).json()
    assert variables["benzene"] == [
        {"name": "area", "label": "Peak area"},
        {"name": "rt", "label": "Retention time"},
        {"name": "w", "label": "Peak width"},
        {"name": "conc_calib", "label": "Calibration concentration"},
    ]

    areas = _points(admin_client, dataset.id, "benzene", variable="area").json()
    times = _points(admin_client, dataset.id, "benzene", variable="rt").json()
    assert any(point["value"] for point in areas)
    assert [p["value"] for p in areas] != [p["value"] for p in times]
    # Flags and point ids belong to the sample, whatever the variable
    assert [p["id"] for p in areas] == [p["id"] for p in times]
    assert all(p["precision"] is None for p in areas)

    # Without variable: the first one, as there is no concentration
    default = _points(admin_client, dataset.id, "benzene")
    assert default.status_code == 200, default.text
    assert default.json() == areas

    missing = _points(admin_client, dataset.id, "benzene", variable="conc")
    assert missing.status_code == 404
    assert "no conc for benzene" in missing.json()["message"]


def test_concentration_is_the_default_variable(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    variables = admin_client.get(
        "/QATool/GetVariablesForDataset", params={"dataset_id": dataset.id}
    ).json()
    assert [v["name"] for v in variables["ethane"]] == [
        "conc",
        "u_expanded",
        "u_precision",
    ]

    concentrations = _points(admin_client, dataset.id, "ethane").json()
    assert concentrations[0]["value"] == 1403.9
    assert concentrations[0]["accuracy"] == 61.83
    # Uncertainties come with concentrations only
    accuracy = _points(admin_client, dataset.id, "ethane", variable="u_expanded").json()
    assert accuracy[0]["value"] == 61.83
    assert accuracy[0]["accuracy"] is None

    assert _points(admin_client, dataset.id, "ethane", variable="nope").status_code == 404


def _stored(session: Session, dataset: Dataset) -> pd.DataFrame:
    table = pd.read_sql_table(dataset.table_name, con=session.get_bind())
    return table.sort_values("dt_start", ignore_index=True)


def test_level0_csv_export_has_every_variable_and_imports_back(
    admin_client: TestClient, session: Session
):
    dataset = _import_lev0(admin_client, session)
    before = _stored(session, dataset)

    response = admin_client.get("/ExportData/ExportCSV", params={"dataset_id": dataset.id})
    assert response.status_code == 200, response.text
    df = pd.read_csv(StringIO(response.text), sep=";", comment="#", dtype=str)
    assert {"status", "dilution_factor", "volume_sample"} <= set(df.columns)
    assert {
        "benzene-PeakArea",
        "benzene-PeakWidth",
        "benzene-RetentionTime",
        "benzene-CalibrationConcentration",
        "benzene-Flag",
    } <= set(df.columns)
    assert "benzene-Value" not in df.columns

    # Imported again (into the same dataset), nothing changes
    file_name = response.headers["content-disposition"].split("''")[1]
    reimport = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": (file_name, response.content, "text/csv")},
        data={"dateFormat": "%d.%m.%Y %H:%M:%S"},
    ).json()
    assert reimport["success"] is True, reimport
    session.expire_all()
    pd.testing.assert_frame_equal(_stored(session, dataset), before)


def test_nas_import_keeps_the_lab_code_of_the_organization(
    admin_client: TestClient, session: Session
):
    """The originators work at the organization: their institution is the
    organization, with its lab code (it used to be created first, without)."""
    dataset = _import_lev0(admin_client, session)

    institution = session.get(Institution, dataset.institution_id)
    assert institution.lab_code == "CH01L"
    lionel = session.exec(select(Person).where(Person.last_name == "Constantin")).one()
    assert lionel.institution_id == institution.id


def test_level0_nas_export(admin_client: TestClient, session: Session):
    """Written at level 0, with the flags as imported: no 980 added to the
    calibration concentrations of the calibration samples (flagged 688/689)."""
    dataset = _import_lev0(admin_client, session)

    response = admin_client.get(
        "/ExportData/ExportNASAAMES", params={"dataset_id": dataset.id}
    )
    assert response.status_code == 200, response.text
    assert ".lev0.nas" in response.headers["content-disposition"]

    exported = EbasNasaAmes()
    exported.read(StringIO(response.text))
    original = EbasNasaAmes()
    original.read(LEV0_FILE)
    df, flags = nas_to_avoca(exported, ebas_flags=True)
    df_original, flags_original = nas_to_avoca(original, ebas_flags=True)

    assert exported.metadata["datalevel"] == "0"
    for column in [("benzene", "area"), ("benzene", "rt"), ("benzene", "conc_calib")]:
        assert df[column].reset_index(drop=True).equals(
            df_original[column].reset_index(drop=True)
        ), column
    assert flags["benzene"].tolist() == flags_original["benzene"].tolist()


def test_export_leaves_out_substances_without_concentration():
    df = pd.DataFrame(
        {
            ("-", "datetime_start"): [1, 2],
            ("A", "conc"): [1.5, 2.5],
            ("A", "flag"): [0, 0],
            ("B", "area"): [10.0, 20.0],
            ("B", "flag"): [0, 0],
        }
    )
    df_flags = pd.DataFrame({"A": [(), ()], "B": [(), (999,)]})

    kept, kept_flags = _concentrations(df, df_flags)

    assert list(kept.columns) == [("-", "datetime_start"), ("A", "conc"), ("A", "flag")]
    assert list(kept_flags.columns) == ["A"]
    with pytest.raises(HTTPException):
        _concentrations(df.drop(columns=[("A", "conc")]), df_flags)
