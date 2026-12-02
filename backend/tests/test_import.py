from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlmodel import Session, delete, select

from ..models import (
    Station,
    StationAccess,
    Dataset,
    DatasetMetadata,
    DatasetPerson,
    DatasetSubstanceLink,
    Person,
    Substance,
)
from ..auth.users import create_user
from ..stations import create_station
from ..routers.imports import import_csv, import_nas
from ..config import settings
from .. import dataset_storage
from .helpers import (
    _import_csv_as,
    _import_flagged_csv,
    _export_csv,
    IMPORTED_A_FLAGS,
    IMPORTED_B_FLAGS,
    IMPORTED_B_VALUES,
)


def _import_csv_with_substance(
    client: TestClient, substance: str, file_name: str = "TEST_20200101_20200102.csv"
) -> dict:
    header = ";".join(
        f"{substance}-{field}" for field in ("value", "accuracy", "precision", "flag")
    )
    content = (
        f"Start;End;{header}\n"
        "2023-01-01 00:56:59;2023-01-01 01:09:00;1.5;0.1;0.2;0.000\n"
    ).encode("utf-8")
    return client.post(
        "/Import/ImportCSV",
        files={"csvFile": (file_name, content, "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    ).json()


def _import_csv_content(client: TestClient, content: str) -> dict:
    return client.post(
        "/Import/ImportCSV",
        files={
            "csvFile": ("TEST_20200101_20200102.csv", content.encode("utf-8"), "text/csv")
        },
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    ).json()


def _dataset_tables(session: Session) -> list[str]:
    return sorted(
        name
        for name in inspect(session.get_bind()).get_table_names()
        if name.split("_")[0] in ("dataset", "flags", "comments")
        and name.split("_")[-1].isdigit()
    )


def test_create_station(session: Session):
    create_station(session, "CH0001G")

    station_in_db = session.get(Station, "CH0001G")
    assert station_in_db is not None


def test_station_code_too_long_is_rejected(session: Session):
    with pytest.raises(ValueError, match="too long"):
        create_station(session, "Test Station")
    assert session.get(Station, "Test Station") is None


def test_import_with_too_long_station_code_is_rejected(admin_client: TestClient):
    response = _import_csv_as(admin_client, "TOOLONGSTATION_20200101_20200102.csv")
    assert response["success"] is False
    assert "too long" in response["message"]


def test_import_csv(admin_client: TestClient):
    test_file = Path(__file__).parent / "test_files" / "TEST_20200101_20200102.csv"
    response = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": (test_file.name, test_file.read_bytes(), "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    )

    assert response.status_code == 200, f"Response content: {response.content}"
    assert response.json().get("success") is True, f"Import failed: {response.json()}"


def test_import_csv_invalid(admin_client: TestClient):
    test_file = Path(__file__).parent / "test_files" / "TEST_badname.csv"
    response = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": (test_file.name, test_file.read_bytes(), "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    )

    assert response.status_code == 400, f"Response content: {response.content}"
    assert response.json().get("success") is False


def test_import_csv_reimport_updates_values_and_adds_flags(
    admin_client: TestClient, session: Session
):
    fname = "TEST_20200101_20200102.csv"
    content_v1 = (
        b"CSV data export from QATool for ACTRIS;\n\n"
        b"Legend:;Flag < 1: Flagged by source;Flag >= 1: Flagged through QATool;Flag = 2: Check data;\n\n"
        b"Start;End;ethane-value;ethane-accuracy;ethane-precision;ethane-flag;"
        b"ethene-value;ethene-accuracy;ethene-precision;ethene-flag\n"
        b"2023-01-01 00:56:59;2023-01-01 01:09:00;1403.9;61.83;5.37;0.000;573.1;25.52;2.46;0.000\n"
        b"2023-01-01 01:57:59;2023-01-01 02:10:00;1373.6;60.52;5.33;0.000;541.2;24.13;2.41;0.000\n"
    )
    # Same rows, but the first ethane value changed and both rows are now flagged.
    content_v2 = (
        content_v1.replace(b"1403.9", b"9999.9")
        .replace(b"5.37;0.000", b"5.37;0.458")
        .replace(b"5.33;0.000", b"5.33;0.458")
    )

    response1 = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": (fname, content_v1, "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    )
    assert response1.json().get("success") is True, response1.json()

    response2 = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": (fname, content_v2, "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    )
    assert response2.json().get("success") is True, response2.json()

    dataset = session.exec(select(Dataset)).first()
    df = pd.read_sql_table(dataset.table_name, con=session.get_bind())
    assert len(df) == 2, "Re-importing the same rows should update, not duplicate them"
    assert df.sort_values("dt_start")["ethane.conc"].tolist() == [9999.9, 1373.6]

    flags_df = pd.read_sql_table(f"flags_{dataset.id}", con=session.get_bind())
    assert len(flags_df) == 2, "Both rows should now have exactly one flag each"

    # Re-importing the exact same (already-flagged) file again must not duplicate flags.
    response3 = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": (fname, content_v2, "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    )
    assert response3.json().get("success") is True, response3.json()
    flags_df_again = pd.read_sql_table(f"flags_{dataset.id}", con=session.get_bind())
    assert (
        len(flags_df_again) == 2
    ), "Re-importing unchanged flags must not duplicate them"


def _flag_range(
    client: TestClient, dataset_id: int, flag: int, start: str, end: str, substance="A"
) -> None:
    """A range flag on `substance`, or on all substances if it is None."""
    response = client.post(
        "/QATool/SetFlagsOnDateRange",
        data={
            "dataset_id": dataset_id,
            "substance": substance or "A",
            "allSubstances": substance is None,
            "flag": flag,
            "start": start,
            "end": end,
        },
    ).json()
    assert response["success"] is True, response


def _flag_rows(session: Session, dataset_id: int) -> list[tuple]:
    """(substance or "*" for all, dt_start, dt_end or None, flag) of each flag row."""
    df = pd.read_sql_table(f"flags_{dataset_id}", con=session.get_bind())
    return sorted(
        (
            "*" if pd.isna(row.substance) else row.substance,
            int(row.dt_start),
            None if pd.isna(row.dt_end) else int(row.dt_end),
            int(row.flag),
        )
        for row in df.itertuples()
    )


def _data_rows(session: Session, dataset: Dataset) -> pd.DataFrame:
    df = pd.read_sql_table(dataset.table_name, con=session.get_bind())
    return df.sort_values("dt_start").reset_index(drop=True)


def test_reimport_after_range_flags(admin_client: TestClient, session: Session):
    """Range flags (dt_end set) next to single-point flags (dt_end NULL) used to
    make the flag matching fail (dt_end read as float vs None)."""
    response = _import_flagged_csv(
        admin_client, IMPORTED_A_FLAGS, IMPORTED_B_FLAGS, IMPORTED_B_VALUES
    )
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()
    _flag_range(admin_client, dataset.id, 147, "2023-01-01T01:00:00Z", "2023-01-01T02:00:00Z")
    _flag_range(
        admin_client, dataset.id, 559, "2023-01-01T00:00:00Z", "2023-01-01T03:00:00Z", None
    )
    flags_before = _flag_rows(session, dataset.id)

    response = _import_flagged_csv(
        admin_client, IMPORTED_A_FLAGS, IMPORTED_B_FLAGS, IMPORTED_B_VALUES
    )

    assert response["success"] is True, response
    assert _flag_rows(session, dataset.id) == flags_before


def test_reimport_skips_flags_covered_by_range_or_all_substance_flags(
    admin_client: TestClient, session: Session
):
    response = _import_flagged_csv(admin_client, ["", "", "", ""], ["", "", "", ""], ["1.5"] * 4)
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()
    _flag_range(admin_client, dataset.id, 147, "2023-01-01T01:00:00Z", "2023-01-01T02:00:00Z")
    _flag_range(
        admin_client, dataset.id, 559, "2023-01-01T00:00:00Z", "2023-01-01T03:00:00Z", None
    )
    flags_before = _flag_rows(session, dataset.id)

    # A: 147 at 01:00 (covered by the range), 147 at 03:00 (not covered);
    # B: 559 at 02:00 (covered by the all-substance flag)
    response = _import_flagged_csv(
        admin_client, ["", "147", "", "147"], ["", "", "559", ""], ["1.5"] * 4
    )

    assert response["success"] is True, response
    added = sorted(set(_flag_rows(session, dataset.id)) - set(flags_before))
    assert added == [("A", 1672542000, None, 147)]


def test_export_then_reimport_changes_nothing(admin_client: TestClient, session: Session):
    response = _import_flagged_csv(
        admin_client, IMPORTED_A_FLAGS, IMPORTED_B_FLAGS, IMPORTED_B_VALUES
    )
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()
    _flag_range(admin_client, dataset.id, 147, "2023-01-01T01:00:00Z", "2023-01-01T02:00:00Z")
    _flag_range(
        admin_client, dataset.id, 559, "2023-01-01T00:00:00Z", "2023-01-01T03:00:00Z", None
    )
    flags_before = _flag_rows(session, dataset.id)
    data_before = _data_rows(session, dataset)

    export = admin_client.get("/ExportData/ExportCSV", params={"dataset_id": dataset.id})
    assert export.status_code == 200, export.text
    # (the export writes its dates as dd.mm.yyyy)
    response = admin_client.post(
        "/Import/ImportCSV",
        files={
            "csvFile": ("TEST_20200101_20200102.csv", export.text.encode(), "text/csv")
        },
        data={"dateFormat": "%d.%m.%Y %H:%M:%S"},
    ).json()

    assert response["success"] is True, response
    assert _flag_rows(session, dataset.id) == flags_before
    pd.testing.assert_frame_equal(_data_rows(session, dataset), data_before)


def test_reimport_keeps_the_columns_the_file_does_not_have(
    admin_client: TestClient, session: Session
):
    response = _import_flagged_csv(admin_client, ["", "", "", ""], ["", "", "", ""], ["1.5"] * 4)
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()

    # Only substance A, new values for the first two points, and a new point
    response = _import_csv_content(
        admin_client,
        "Start;End;A-Value;A-Accuracy;A-Precision;A-Flag\n"
        "2023-01-01 00:00:00;2023-01-01 01:00:00;7.5;0.1;0.2;\n"
        "2023-01-01 01:00:00;2023-01-01 02:00:00;8.5;0.1;0.2;\n"
        "2023-01-01 05:00:00;2023-01-01 06:00:00;9.5;0.1;0.2;\n",
    )

    assert response["success"] is True, response
    df = _data_rows(session, dataset)
    assert df["A.conc"].tolist() == [7.5, 8.5, 1.5, 1.5, 9.5]
    # B keeps its values; the new point has none
    assert df["B.conc"].tolist()[:4] == [1.5] * 4
    assert pd.isna(df["B.conc"].iloc[4])


def test_reimport_of_a_missing_value_keeps_the_stored_one(
    admin_client: TestClient, session: Session
):
    response = _import_flagged_csv(admin_client, ["", "", "", ""], ["", "", "", ""], ["1.5"] * 4)
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()

    # B at 01:00 is now missing (9999, flag 999), as in an export of a 999 point
    response = _import_flagged_csv(
        admin_client, ["", "", "", ""], ["", "999", "", ""], ["1.5", "9999", "1.5", "1.5"]
    )

    assert response["success"] is True, response
    assert _data_rows(session, dataset)["B.conc"].tolist() == [1.5] * 4
    assert ("B", 1672534800, None, 999) in _flag_rows(session, dataset.id)


def test_substance_names_cannot_inject_sql(admin_client: TestClient, session: Session):
    """Substance names come from the uploaded file and end up in column names."""
    substance = "x\" DOUBLE, ADD COLUMN \"pwned [b] 'q' (1,2)"
    response = _import_csv_with_substance(admin_client, substance)
    assert response["success"] is True, response

    dataset = session.exec(select(Dataset)).one()
    columns = {
        col["name"]
        for col in inspect(session.get_bind()).get_columns(dataset.table_name)
    }
    assert columns == {
        "dt_start",
        "dt_end",
        f"{substance}.conc",
        f"{substance}.u_expanded",
        f"{substance}.u_precision",
    }

    points = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": substance},
    ).json()
    assert [p["value"] for p in points] == [1.5]

    point = admin_client.get(
        "/QATool/GetPoint", params={"pointId": points[0]["id"]}
    ).json()
    assert point["value"] == 1.5


def test_substance_names_with_backticks_are_rejected(
    admin_client: TestClient, session: Session
):
    response = _import_csv_with_substance(admin_client, "x` DOUBLE, ADD COLUMN `pwned")
    assert response["success"] is False
    assert "backtick" in response["message"]
    assert session.exec(select(Dataset)).all() == []


def test_substance_names_with_dots_are_read_back(
    admin_client: TestClient, session: Session
):
    """Columns are stored as `<substance>.<field>`; the substance may contain dots."""
    response = _import_csv_with_substance(admin_client, "PM2.5")
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()

    points = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "PM2.5"},
    ).json()
    assert [p["value"] for p in points] == [1.5]

    export = admin_client.get("/ExportData/ExportCSV", params={"dataset_id": dataset.id})
    assert export.status_code == 200, export.text
    assert "PM2.5-Value;" in export.text
    assert "PM2-" not in export.text
    # The file name, encoded: <station>_<start date>_<revision>.csv
    disposition = export.headers["content-disposition"]
    assert disposition.startswith("attachment; filename*=UTF-8''")
    assert disposition.endswith(".csv")


def test_import_keeps_every_ebas_flag(admin_client: TestClient, session: Session):
    response = _import_flagged_csv(
        admin_client, IMPORTED_A_FLAGS, IMPORTED_B_FLAGS, IMPORTED_B_VALUES
    )
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()

    points = admin_client.get(
        "/QATool/GetTimeSeriesData", params={"dataset_id": dataset.id, "substance": "A"}
    ).json()
    # Flags of a point stay on that point (they don't spill over to the next one)
    assert [sorted(f["value"] for f in p["flags"]) for p in points] == [
        [147, 559],
        [],
        [559],
        [653],
    ]

    df = _export_csv(admin_client, dataset.id)
    assert df["A-Flag"].tolist() == ["147559", "000", "559", "653"]
    assert df["B-Flag"].tolist() == ["000", "999", "000", "000"]
    assert set(df["B-Value"].iloc[1]) == {"9"}

    # Importing the same file again does not duplicate the flags
    response = _import_flagged_csv(
        admin_client, IMPORTED_A_FLAGS, IMPORTED_B_FLAGS, IMPORTED_B_VALUES
    )
    assert response["success"] is True, response
    flags_df = pd.read_sql_table(f"flags_{dataset.id}", con=session.get_bind())
    assert len(flags_df) == 5


def test_substance_names_with_underscores_are_rejected(
    admin_client: TestClient, session: Session
):
    response = _import_csv_with_substance(admin_client, "n_butane")
    assert response["success"] is False
    assert "underscore" in response["message"]
    assert session.exec(select(Dataset)).all() == []


def test_substance_names_with_semicolons_are_rejected():
    # The CSV itself is ";"-separated, so check the validation directly
    with pytest.raises(ValueError, match="semicolon"):
        dataset_storage.validate_substance_names(["ethane", "a;b"])


def test_substance_names_keep_their_case(admin_client: TestClient, session: Session):
    def substances_of(file_name: str) -> list[str]:
        dataset = session.exec(
            select(Dataset).where(Dataset.name == file_name.removesuffix(".csv"))
        ).one()
        return admin_client.get(
            "/QATool/GetSubstancesForDataset", params={"dataset_id": dataset.id}
        ).json()

    first, other = "TEST_20200101_20200102.csv", "TEST_20200301_20200302.csv"
    assert _import_csv_with_substance(admin_client, "CCl4", first)["success"] is True

    # One spelling per dataset: its columns are named by substance, and column
    # names are case-insensitive
    response = _import_csv_with_substance(admin_client, "ccl4", first)
    assert response["success"] is False
    assert "differ only by case" in response["message"]
    assert substances_of(first) == ["CCl4"]

    # Another dataset keeps its own spelling: a substance of its own
    assert _import_csv_with_substance(admin_client, "ccl4", other)["success"] is True
    assert substances_of(other) == ["ccl4"]
    session.expire_all()
    assert sorted(s.name for s in session.exec(select(Substance)).all()) == ["CCl4", "ccl4"]


def test_substance_names_differing_only_by_case_in_a_file_are_rejected():
    with pytest.raises(ValueError, match="'CO' and 'Co' differ only by case"):
        dataset_storage.validate_substance_names(["CO", "NO", "Co"])


def test_failed_import_leaves_nothing_behind(admin_client: TestClient, session: Session):
    # The same start time twice: fails while storing the data
    content = (
        "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag\n"
        "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;147\n"
        "2023-01-01 00:00:00;2023-01-01 00:30:00;1.6;0.1;0.2;000\n"
    )
    response = _import_csv_content(admin_client, content)
    assert response["success"] is False
    assert "Duplicate" in response["message"]

    assert session.exec(select(Dataset)).all() == []
    assert session.exec(select(DatasetMetadata)).all() == []
    assert session.exec(select(DatasetSubstanceLink)).all() == []
    assert _dataset_tables(session) == []


def test_failed_reimport_keeps_the_existing_dataset(
    admin_client: TestClient, session: Session, monkeypatch
):
    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag\n"
    response = _import_csv_content(
        admin_client, header + "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;147\n"
    )
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()

    def fail(*args, **kwargs):
        raise RuntimeError("disk full")

    # Fails after the new flag, the new substance column and the deletion of
    # the old row were written
    monkeypatch.setattr(dataset_storage, "_upsert_data_rows", fail)
    response = _import_csv_content(
        admin_client,
        "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag;"
        "propane-Value;propane-Accuracy;propane-Precision;propane-Flag\n"
        "2023-01-01 00:00:00;2023-01-01 00:30:00;9.9;0.1;0.2;559;1;0.1;0.2;000\n",
    )
    assert response["success"] is False
    monkeypatch.undo()

    assert session.exec(select(Dataset)).one().id == dataset.id
    points = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "ethane"},
    ).json()
    assert [p["value"] for p in points] == [1.5]
    assert [f["value"] for f in points[0]["flags"]] == [147]


def test_csv_reimport_registers_new_substances(
    admin_client: TestClient, session: Session
):
    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag"
    row = "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;000"
    response = _import_csv_content(admin_client, f"{header}\n{row}\n")
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()

    response = _import_csv_content(
        admin_client,
        f"{header};propane-Value;propane-Accuracy;propane-Precision;propane-Flag\n"
        f"{row};2.5;0.1;0.2;000\n",
    )
    assert response["success"] is True, response

    substances = admin_client.get(
        "/QATool/GetSubstancesForDataset", params={"dataset_id": dataset.id}
    ).json()
    assert sorted(substances) == ["ethane", "propane"]
    points = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "propane"},
    ).json()
    assert [p["value"] for p in points] == [2.5]


NAS_FILE = Path(__file__).parent / "test_files" / "GC_offline_lev2.nas"


def _import_nas(client: TestClient, content: bytes) -> dict:
    return client.post(
        "/Import/ImportNas",
        files={"nasFile": (NAS_FILE.name, content, "text/plain")},
    ).json()


def test_nas_reimport_updates_the_dataset(admin_client: TestClient, session: Session):
    content = NAS_FILE.read_bytes()
    response = _import_nas(admin_client, content)
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()
    links = session.exec(select(DatasetSubstanceLink)).all()
    assert links

    old_description = b"initial revision, automatically generated, manually inspected"
    assert old_description in content
    response = _import_nas(
        admin_client, content.replace(old_description, b"second import")
    )
    assert response["success"] is True, response

    assert session.exec(select(Dataset)).one().id == dataset.id
    assert len(session.exec(select(DatasetSubstanceLink)).all()) == len(links)

    metadata = session.exec(
        select(DatasetMetadata).where(DatasetMetadata.dataset_id == dataset.id)
    ).all()
    keys = [row.key for row in metadata]
    assert len(keys) == len(set(keys)), "metadata must not be duplicated"
    values = [row.value for row in metadata]
    assert "second import" in values
    assert old_description.decode() not in values


def _metadata(session: Session, dataset_id: int) -> dict[tuple, str]:
    return {
        (row.substance, row.variable, row.key): row.value
        for row in session.exec(
            select(DatasetMetadata).where(DatasetMetadata.dataset_id == dataset_id)
        )
    }


def _persons(session: Session, dataset_id: int, role: str) -> list[str]:
    rows = session.exec(
        select(DatasetPerson, Person)
        .join(Person, Person.id == DatasetPerson.person_id)
        .where(DatasetPerson.dataset_id == dataset_id, DatasetPerson.role == role)
        .order_by(DatasetPerson.position)
    ).all()
    return [person.last_name for _, person in rows]


def test_nas_reimport_merges_metadata_and_persons(
    admin_client: TestClient, session: Session
):
    response = _import_nas(admin_client, NAS_FILE.read_bytes())
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()
    originators = _persons(session, dataset.id, "originator")
    assert originators

    # Edits on the Manage page
    rows = {
        (row.substance, row.variable, row.key): row
        for row in session.exec(
            select(DatasetMetadata).where(DatasetMetadata.dataset_id == dataset.id)
        )
    }
    session.delete(rows[(None, None, "instr_model")])  # removed: filled again
    rows[(None, None, "unit")].value = "nmol/mol"  # conflicts with the file's
    session.add(rows[(None, None, "unit")])
    for key, substance, variable, value in [
        ("abs_cross_section", None, None, "kept"),  # not in the file
        ("comment", "ethane", "conc", "kept"),  # column value not in the file
        ("matrix", "ethane", "conc", "aerosol"),  # file: global "air" for all columns
        ("matrix", "benzene", "conc", "aerosol"),  # column not in the file
    ]:
        session.add(
            DatasetMetadata(
                dataset_id=dataset.id,
                substance=substance,
                variable=variable,
                key=key,
                value=value,
            )
        )
    extra = Person(first_name="Ann", last_name="Added-In-The-App")
    session.add(extra)
    session.commit()
    session.add(
        DatasetPerson(
            dataset_id=dataset.id, person_id=extra.id, role="originator", position=5
        )
    )
    session.commit()

    response = _import_nas(admin_client, NAS_FILE.read_bytes())

    assert response["success"] is True, response
    metadata = _metadata(session, dataset.id)
    assert metadata[(None, None, "instr_model")] == "AUTOCAN 2_4"
    assert metadata[(None, None, "unit")] == "pmol/mol"
    assert metadata[(None, None, "abs_cross_section")] == "kept"
    assert metadata[("ethane", "conc", "comment")] == "kept"
    assert ("ethane", "conc", "matrix") not in metadata
    assert metadata[("benzene", "conc", "matrix")] == "aerosol"
    # The file's persons are not added twice; the one added in the app stays
    assert _persons(session, dataset.id, "originator") == originators + [
        "Added-In-The-App"
    ]


def test_nas_reimport_adds_new_persons_after_the_existing_ones(
    admin_client: TestClient, session: Session
):
    content = NAS_FILE.read_bytes()
    response = _import_nas(admin_client, content)
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()
    submitters = _persons(session, dataset.id, "submitter")
    assert len(submitters) == 1
    session.exec(
        delete(DatasetPerson).where(
            DatasetPerson.dataset_id == dataset.id, DatasetPerson.role == "submitter"
        )
    )
    other = Person(first_name="Bea", last_name="Existing")
    session.add(other)
    session.commit()
    session.add(
        DatasetPerson(dataset_id=dataset.id, person_id=other.id, role="submitter")
    )
    session.commit()

    response = _import_nas(admin_client, content)

    assert response["success"] is True, response
    assert _persons(session, dataset.id, "submitter") == ["Existing"] + submitters


ONE_ROW_CSV = (
    "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag\n"
    "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;000\n"
)


def test_import_does_not_change_an_existing_station(
    admin_client: TestClient, session: Session
):
    station = Station(code="TEST", display_name="Test station", is_active=False)
    session.add(station)
    session.commit()

    response = _import_csv_content(admin_client, ONE_ROW_CSV)
    assert response["success"] is True, response

    session.refresh(station)
    assert station.display_name == "Test station"
    assert station.is_active is False


def test_import_of_a_new_station_lets_every_user_view_it(
    admin_client: TestClient, session: Session
):
    user = create_user(session, "bob", "pw", roles=[], station_access=[])
    assert session.get(Station, "TEST") is None

    response = _import_csv_content(admin_client, ONE_ROW_CSV)
    assert response["success"] is True, response

    access = session.exec(
        select(StationAccess).where(
            StationAccess.user_id == user.id, StationAccess.station_code == "TEST"
        )
    ).one()
    assert (access.can_qa, access.can_import, access.can_flag, access.can_delete) == (
        True,
        False,
        False,
        False,
    )


def test_failed_import_of_a_new_station_removes_the_station(
    admin_client: TestClient, session: Session
):
    create_user(session, "bob", "pw", roles=[], station_access=[])
    content = ONE_ROW_CSV + ONE_ROW_CSV.splitlines()[1] + "\n"  # duplicate time
    response = _import_csv_content(admin_client, content)
    assert response["success"] is False

    assert session.get(Station, "TEST") is None
    assert session.exec(select(StationAccess)).all() == []


def _import_csv_bytes(client: TestClient, content: bytes) -> dict:
    return client.post(
        "/Import/ImportCSV",
        files={"csvFile": ("TEST_20200101_20200102.csv", content, "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    ).json()


def test_csv_header_after_long_comments(admin_client: TestClient, capsys):
    # More than 1000 bytes before the header, with multi-byte characters
    comments = "".join(f"# Mesure n°{i}: données vérifiées\n" for i in range(60))
    content = (comments + ONE_ROW_CSV).encode("utf-8")
    assert len(comments.encode("utf-8")) > 1000

    response = _import_csv_bytes(admin_client, content)
    assert response["success"] is True, response
    # No debug output of the file's lines
    assert "Mesure" not in capsys.readouterr().out


def test_csv_with_byte_order_mark(admin_client: TestClient):
    # Excel's "CSV UTF-8" starts with a byte order mark
    response = _import_csv_bytes(admin_client, b"\xef\xbb\xbf" + ONE_ROW_CSV.encode())
    assert response["success"] is True, response


def test_csv_not_utf8_is_rejected_clearly(admin_client: TestClient):
    content = ("# Données\n" + ONE_ROW_CSV).encode("latin-1")
    response = _import_csv_bytes(admin_client, content)
    assert response["success"] is False
    assert "UTF-8" in response["message"]


def test_imports_run_in_the_thread_pool():
    """Imports are slow and synchronous: as `async def` they would block the
    server for every user until they finish."""
    import inspect as py_inspect

    assert not py_inspect.iscoroutinefunction(import_csv)
    assert not py_inspect.iscoroutinefunction(import_nas)


def test_too_large_upload_is_rejected(
    admin_client: TestClient, session: Session, monkeypatch
):
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    comments = "# padding\n" * 120_000  # 1.2 MB
    response = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": ("TEST_20200101_20200102.csv", comments + ONE_ROW_CSV)},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    )
    assert response.status_code == 413
    assert response.json() == {
        "success": False,
        "message": "File too large (maximum 1 MB)",
    }
    assert session.exec(select(Dataset)).all() == []

    # Below the limit it is accepted
    monkeypatch.setattr(settings, "max_upload_mb", 2)
    assert _import_csv_bytes(admin_client, (comments + ONE_ROW_CSV).encode())["success"]


def test_import_with_a_missing_end_time_is_accepted(
    admin_client: TestClient, session: Session
):
    """A measurement at a single time has no end time: stored without one."""
    response = _import_csv_content(
        admin_client,
        "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag\n"
        "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;000\n"
        "2023-01-01 01:00:00;;2.5;0.1;0.2;000\n",
    )

    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()
    points = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "ethane"},
    ).json()
    assert [(point["endTime"], point["value"]) for point in points] == [
        ("2023-01-01T00:30:00Z", 1.5),
        (None, 2.5),
    ]


def test_import_without_any_end_time_is_accepted(
    admin_client: TestClient, session: Session
):
    response = _import_csv_content(
        admin_client,
        "Start;End;CO2-Value;CO2-Flag\n"
        "2018-09-07 00:00:00;;415.2;000\n"
        "2018-09-08 00:00:00;;416.8;559\n",
    )

    assert response["success"] is True, response


def test_import_with_a_missing_start_time_is_rejected(
    admin_client: TestClient, session: Session
):
    response = _import_csv_content(
        admin_client,
        "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag\n"
        "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;000\n"
        ";2023-01-01 01:30:00;1.5;0.1;0.2;000\n",
    )

    assert response["success"] is False
    assert response["message"].endswith(
        "1 row(s) have no start time, the first one is data row 2"
    ), response
    assert session.exec(select(Dataset)).all() == []


def test_start_times_in_the_same_second_are_duplicates(admin_client: TestClient):
    """Times are stored in whole seconds: two in one second would collide in the
    database (500) instead of the duplicate message."""
    response = admin_client.post(
        "/Import/ImportCSV",
        files={
            "csvFile": (
                "TEST_20200101_20200102.csv",
                "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag\n"
                "2023-01-01 00:00:00.200;2023-01-01 00:30:00.000;1.5;0.1;0.2;000\n"
                "2023-01-01 00:00:00.700;2023-01-01 00:30:00.000;1.5;0.1;0.2;000\n",
                "text/csv",
            )
        },
        data={"dateFormat": "%Y-%m-%d %H:%M:%S.%f"},
    )

    assert response.status_code == 400, response.json()
    assert response.json()["message"].endswith(
        "Duplicate start times (to the second) in dataset 1: 2023-01-01 00:00:00"
    ), response.json()


CSV_HEADER = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag\n"


def test_unexpected_import_errors_are_not_shown(
    admin_client: TestClient, session: Session, monkeypatch, caplog
):
    """Their text can hold SQL or values: only in the server log."""

    def fail(*args, **kwargs):
        raise RuntimeError("INSERT INTO dataset_1 (secret) VALUES (42)")

    monkeypatch.setattr(dataset_storage, "_upsert_data_rows", fail)
    with caplog.at_level("ERROR", logger="backend.routers.imports"):
        response = admin_client.post(
            "/Import/ImportCSV",
            files={
                "csvFile": (
                    "TEST_20200101_20200102.csv",
                    (CSV_HEADER + "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;147\n").encode(),
                    "text/csv",
                )
            },
            data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
        )

    assert response.status_code == 500
    assert "secret" not in response.text
    assert "unexpected error" in response.json()["message"]
    assert "secret" in caplog.text


def test_file_errors_are_shown(admin_client: TestClient):
    response = _import_csv_content(admin_client, "no header here\n")

    assert response["success"] is False
    assert "Could not find the header row" in response["message"]


def _post_csv(admin_client: TestClient, content: str):
    return admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": ("TEST_20200101_20200102.csv", content, "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    )


def test_failed_reimport_adds_no_substance_even_when_the_schema_change_commits(
    admin_client: TestClient, session: Session, monkeypatch
):
    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag"
    row = "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;000"
    assert _post_csv(admin_client, f"{header}\n{row}\n").json()["success"] is True

    # MySQL commits the open transaction on ALTER TABLE
    add_columns = dataset_storage._ensure_dataset_data_columns

    def add_columns_and_commit(db, *args):
        add_columns(db, *args)
        db.commit()

    def fail(*args, **kwargs):
        raise RuntimeError("the insert failed")

    monkeypatch.setattr(dataset_storage, "_ensure_dataset_data_columns", add_columns_and_commit)
    monkeypatch.setattr(dataset_storage, "_upsert_data_rows", fail)

    response = _post_csv(
        admin_client,
        f"{header};propane-Value;propane-Accuracy;propane-Precision;propane-Flag\n"
        f"{row};2.5;0.1;0.2;000\n",
    )

    assert response.status_code == 500
    session.expire_all()
    dataset = session.exec(select(Dataset)).one()
    assert [substance.name for substance in dataset.substances] == ["ethane"]


def test_reimport_is_undone_when_the_dataset_is_locked_during_it(
    admin_client: TestClient, session: Session, monkeypatch
):
    """The schema change commits on MySQL, releasing the row lock taken before it:
    the dataset is locked again right after it, before anything is written, and
    the import refused if it was locked meanwhile."""
    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag"
    assert _post_csv(
        admin_client, f"{header}\n2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;000\n"
    ).json()["success"] is True
    dataset = session.exec(select(Dataset)).one()

    add_columns = dataset_storage._ensure_dataset_data_columns

    def add_columns_commit_and_get_locked(db, *args):
        added = add_columns(db, *args)
        db.commit()
        # Someone locks the dataset while the import goes on
        dataset.locked = True
        session.add(dataset)
        session.commit()
        return added

    monkeypatch.setattr(
        dataset_storage, "_ensure_dataset_data_columns", add_columns_commit_and_get_locked
    )

    response = _post_csv(
        admin_client,
        f"{header};propane-Value;propane-Accuracy;propane-Precision;propane-Flag\n"
        "2023-01-01 00:00:00;2023-01-01 00:30:00;9.9;0.1;0.2;000;2.5;0.1;0.2;000\n",
    )

    assert response.status_code == 423
    assert "locked" in response.json()["message"]
    points = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "ethane"},
    ).json()
    assert [point["value"] for point in points] == [1.5]


def test_reimport_locks_the_dataset_again_before_writing(
    admin_client: TestClient, session: Session, monkeypatch
):
    """After new data columns (a commit on MySQL), the dataset is locked again
    before the substances, flags or rows are written; not without new columns."""
    from ..routers import imports

    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag"
    row = "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;000"
    assert _post_csv(admin_client, f"{header}\n{row}\n").json()["success"] is True

    events = []
    for module, name in [
        (imports, "_ensure_unlocked"),
        (dataset_storage, "_ensure_dataset_data_columns"),
        (dataset_storage, "register_dataset_substances"),
        (dataset_storage, "_upsert_data_rows"),
    ]:
        original = getattr(module, name)

        def recorded(*args, _original=original, _name=name, **kwargs):
            events.append(_name)
            return _original(*args, **kwargs)

        monkeypatch.setattr(module, name, recorded)

    new = ";propane-Value;propane-Accuracy;propane-Precision;propane-Flag"
    assert _post_csv(
        admin_client, f"{header}{new}\n{row};2.5;0.1;0.2;000\n"
    ).json()["success"] is True
    assert events == [
        "_ensure_unlocked",
        "_ensure_dataset_data_columns",
        "_ensure_unlocked",
        "register_dataset_substances",
        "_upsert_data_rows",
    ]

    events.clear()
    assert _post_csv(admin_client, f"{header}\n{row}\n").json()["success"] is True
    assert events == [
        "_ensure_unlocked",
        "_ensure_dataset_data_columns",
        "register_dataset_substances",
        "_upsert_data_rows",
    ]


def test_import_deadlock_is_a_conflict(admin_client: TestClient, monkeypatch):
    """MySQL undid the import to end a deadlock with another request: 409, to
    try again (not a 500)."""
    from sqlalchemy.exc import OperationalError

    def deadlock(*args, **kwargs):
        raise OperationalError(
            "INSERT", {}, Exception(1213, "Deadlock found when trying to get lock")
        )

    monkeypatch.setattr(dataset_storage, "_upsert_data_rows", deadlock)
    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag"
    response = _post_csv(
        admin_client, f"{header}\n2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;000\n"
    )

    assert response.status_code == 409
    assert "try again" in response.json()["message"]


def test_infinite_values_are_refused(admin_client: TestClient, session: Session):
    """MySQL can't store inf: the file is refused (400) before anything is written."""
    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag"
    response = _post_csv(
        admin_client,
        f"{header}\n"
        "2023-01-01 00:00:00;2023-01-01 00:30:00;inf;0.1;0.2;000\n"
        "2023-01-01 01:00:00;2023-01-01 01:30:00;1.5;-inf;0.2;000\n",
    )

    assert response.status_code == 400
    message = response.json()["message"]
    assert "Infinite values can't be imported (2)" in message
    assert "ethane.conc at 2023-01-01 00:00:00" in message
    assert "ethane.u_expanded at 2023-01-01 01:00:00" in message
    assert session.exec(select(Dataset)).all() == []


def test_reimport_with_infinite_values_changes_nothing(
    admin_client: TestClient, session: Session
):
    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag"
    row = "2023-01-01 00:00:00;2023-01-01 00:30:00;{};0.1;0.2;000"
    assert _post_csv(admin_client, f"{header}\n{row.format(1.5)}\n").json()["success"]
    dataset = session.exec(select(Dataset)).one()

    new = ";propane-Value;propane-Accuracy;propane-Precision;propane-Flag"
    response = _post_csv(
        admin_client, f"{header}{new}\n{row.format(2.5)};inf;0.1;0.2;000\n"
    )

    assert response.status_code == 400
    points = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "ethane"},
    ).json()
    assert [point["value"] for point in points] == [1.5]
    columns = {col["name"] for col in inspect(session.connection()).get_columns(dataset.table_name)}
    assert "propane.conc" not in columns


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (
            "Start;End;ethane-Value;ethane-Flag\n",
            "The file has no data rows after the header row.",
        ),
        (
            "Start;End;ethane-Value;ethane-Flag\n \n\n",
            "The file has no data rows after the header row.",
        ),
        (
            "Start;ethane-Value;ethane-Flag\n2023-01-01 00:00:00;1.5;000\n",
            "The header row must have the columns Start and End (End can be empty): "
            "End not found.",
        ),
    ],
)
def test_badly_formed_csv_is_refused(
    admin_client: TestClient, session: Session, content: str, message: str
):
    response = _post_csv(admin_client, content)

    assert response.status_code == 400
    assert response.json()["message"] == f"Importing the CSV file failed: {message}"
    assert session.exec(select(Dataset)).all() == []


def test_lower_case_start_and_end_are_accepted(admin_client: TestClient):
    response = _post_csv(
        admin_client,
        "start;end;ethane-Value;ethane-Flag\n"
        "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;000\n",
    )

    assert response.json()["success"] is True, response.json()


@pytest.mark.parametrize(
    "before_header",
    ["", "# comment\n\n", "# comment\n   \n", "\t\n\n", "   \r\n# comment\r\n", ";;\n"],
)
def test_lines_before_the_header_are_skipped(
    admin_client: TestClient, session: Session, before_header: str
):
    response = _post_csv(
        admin_client,
        before_header + "Start;End;ethane-Value\n"
        "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5\n"
        "2023-01-01 01:00:00;2023-01-01 01:30:00;2.5\n",
    )

    assert response.json()["success"] is True, response.json()
    df, _ = dataset_storage.read_dataset(session, session.exec(select(Dataset)).one())
    assert df[("ethane", "conc")].tolist() == [1.5, 2.5]


def test_time_series_values_are_rounded_to_4_decimals(
    admin_client: TestClient, session: Session
):
    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag"
    rows = [
        "2023-01-01 00:00:00;2023-01-01 00:30:00;1403.98765;0.00012345;0.00004;000",
        "2023-01-01 01:00:00;2023-01-01 01:30:00;;;;000",
    ]
    assert _post_csv(admin_client, "\n".join([header, *rows]) + "\n").json()["success"]
    dataset = session.exec(select(Dataset)).one()

    points = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "ethane"},
    ).json()

    assert [(p["value"], p["accuracy"], p["precision"]) for p in points] == [
        (1403.9877, 0.0001, 0.0),
        (None, None, None),
    ]
    point = admin_client.get("/QATool/GetPoint", params={"pointId": points[0]["id"]}).json()
    assert point["value"] == 1403.9877


@pytest.mark.parametrize(
    ("length", "message"),
    [
        # Longer than the substance list's column
        (70, "Substance names can have at most 64 characters"),
        # Fits, but not "<name>.u_expanded" (MySQL column names: 64 characters)
        (58, "Substance and variable names together can have at most 63 characters"),
    ],
)
def test_too_long_substance_names_are_refused(
    admin_client: TestClient, session: Session, length, message
):
    name = "x" * length
    response = _post_csv(
        admin_client,
        f"Start;End;{name}-Value;{name}-Accuracy;{name}-Precision;{name}-Flag\n"
        "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;000\n",
    )

    assert response.status_code == 400
    assert message in response.json()["message"]
    assert session.exec(select(Dataset)).all() == []


def test_csv_extension_in_upper_case_is_accepted(admin_client: TestClient, session: Session):
    """The import page accepts `.CSV`: the server reads the name the same way."""
    csv = (Path(__file__).parent / "test_files" / "TEST_20200101_20200102.csv").read_bytes()

    response = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": ("TEST_20200101_20200102.CSV", csv, "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    ).json()

    assert response["success"] is True, response
    assert session.exec(select(Dataset)).one().name == "TEST_20200101_20200102"


DATE_FORMAT_CSV = b"Start;End;ben-Value;ben-Flag\n2023-05-17 09:30:01;;0.5;0\n"


def _import_with_date_format(client: TestClient, date_format: str):
    return client.post(
        "/Import/ImportCSV",
        files={"csvFile": ("TEST_20200101_20200102.csv", DATE_FORMAT_CSV, "text/csv")},
        data={"dateFormat": date_format},
    )


@pytest.mark.parametrize("date_format", ["YYYY-mm-dd HH:MM:SS", "dd.mm.yyyy"])
def test_import_rejects_date_format_without_codes(
    admin_client: TestClient, session: Session, date_format: str
):
    response = _import_with_date_format(admin_client, date_format)
    assert response.status_code == 400
    assert "use Python codes starting with %" in response.json()["message"]
    assert session.exec(select(Dataset)).first() is None


@pytest.mark.parametrize(
    "date_format, message",
    [
        ("%Y-%M-%d %H:%M:%S", "%M used more than once (%m is the month, %M the minute)"),
        ("%d.%m.%Y %d:%M", "%d used more than once."),
    ],
)
def test_import_rejects_code_used_twice(
    admin_client: TestClient, session: Session, date_format: str, message: str
):
    """pandas fails with a regular expression error on these, which gave a 500."""
    response = _import_with_date_format(admin_client, date_format)
    assert response.status_code == 400
    assert message in response.json()["message"]
    assert session.exec(select(Dataset)).first() is None


def test_literal_percent_is_not_a_code_used_twice(
    admin_client: TestClient, session: Session
):
    response = _import_with_date_format(admin_client, "%Y-%m-%d %H:%M:%S%%%%")
    # Passes the check: then fails reading the file (no %% in it), not with a 500
    assert response.status_code == 400
    assert "used more than once" not in response.json()["message"]


def test_date_format_checked_after_the_rights(station_user: TestClient):
    """A user without the right for the station is told so, whatever the format."""
    response = station_user.post(
        "/Import/ImportCSV",
        files={"csvFile": ("OTHER_20200101_20200102.csv", DATE_FORMAT_CSV, "text/csv")},
        data={"dateFormat": "YYYY-mm-dd"},
    )
    assert response.status_code == 403
    # The station's check, not the one of the import right
    assert "station 'OTHER'" in response.json()["message"]
