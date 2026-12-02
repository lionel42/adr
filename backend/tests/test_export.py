
import tracemalloc

import pandas as pd
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from .. import dataset_storage
from ..models import Dataset
from .helpers import (
    _import_flagged_csv,
    _export_csv,
    IMPORTED_A_FLAGS,
    IMPORTED_B_FLAGS,
    IMPORTED_B_VALUES,
)


def test_export_contains_every_flag(admin_client: TestClient, session: Session):
    response = _import_flagged_csv(
        admin_client, IMPORTED_A_FLAGS, IMPORTED_B_FLAGS, IMPORTED_B_VALUES
    )
    assert response["success"] is True, response
    dataset = session.exec(select(Dataset)).one()

    def set_on_point(hour: int, flag: int, all_substances: bool = False):
        response = admin_client.post(
            "/QATool/SetFlagsOnPoints",
            data={
                "pointIds": f"202301010{hour}0000_A_{dataset.id}",
                "flag": flag,
                "flagAllSubstances": all_substances,
            },
        ).json()
        assert response["success"] is True, response

    set_on_point(0, 654)
    set_on_point(2, 999, all_substances=True)
    # 000 ("Valid", set by earlier versions; now refused) is not a flag
    dataset_storage.flag_points(
        session, dataset.id, [("A", int(pd.Timestamp("2023-01-01 03:00", tz="UTC").timestamp()))],
        0, "", "admin", created_at=pd.Timestamp.now(tz="UTC").to_pydatetime(),
    )
    session.commit()
    stored = pd.read_sql_table(f"flags_{dataset.id}", con=session.get_bind())
    assert 0 in stored["flag"].tolist()
    response = admin_client.post(
        "/QATool/SetFlagsOnDateRange",
        data={
            "dataset_id": dataset.id,
            "substance": "A",
            "allSubstances": False,
            "flag": 147,
            "start": "2023-01-01T01:00:00Z",
            "end": "2023-01-01T03:00:00Z",  # excluded
        },
    ).json()
    assert response["success"] is True, response

    df = _export_csv(admin_client, dataset.id)
    assert df["A-Flag"].tolist() == ["147559654", "147", "147559999", "653"]
    assert df["B-Flag"].tolist() == ["000", "999", "999", "000"]
    # Values flagged invalid are written as they are; the file's 9999 (missing,
    # flagged 999) was read as missing, and is written as 9s
    assert df["A-Value"].iloc[2] == "1.5"
    assert df["B-Value"].iloc[2] == "1.5"
    assert set(df["B-Value"].iloc[1]) == {"9"}
    assert df["A-Value"].iloc[3] == "1.5"

    # The NAS export (avoca flags) doesn't crash on flags avoca doesn't know
    response = admin_client.get(
        "/ExportData/ExportNASAAMES", params={"dataset_id": dataset.id}
    )
    assert response.status_code == 200, response.text


def test_point_ebas_flags():
    dt_start = pd.Series(pd.to_datetime(["2023-01-01 00:00", "2023-01-01 01:00", "2023-01-01 02:00"]))
    annotations = pd.DataFrame(
        [
            # substance, dt_start, dt_end, flag
            ("A", dt_start[0], pd.NaT, 147),  # one point
            ("A", dt_start[0], pd.NaT, 559),
            ("B", dt_start[1], dt_start[2], 999),  # a range
            (None, dt_start[2], pd.NaT, 653),  # all substances
            ("A", dt_start[1], pd.NaT, 0),  # valid: not a flag
            ("C", dt_start[0], pd.NaT, 147),  # not a substance of the dataset
            ("A", pd.Timestamp("2022-01-01"), pd.NaT, 147),  # not a point
        ],
        columns=["substance", "dt_start", "dt_end", "flag"],
    )

    flags = dataset_storage.point_ebas_flags(annotations, dt_start, ["A", "B"])

    assert flags["A"].tolist() == [(147, 559), (), (653,)]
    assert flags["B"].tolist() == [(), (999,), (653, 999)]
    assert flags.index.equals(dt_start.index)


def test_point_ebas_flags_range_on_unsorted_points():
    dt_start = pd.Series(pd.to_datetime(["2023-01-03", "2023-01-01", "2023-01-02"]))
    annotations = pd.DataFrame(
        [("A", pd.Timestamp("2023-01-02"), pd.Timestamp("2023-01-03"), 999)],
        columns=["substance", "dt_start", "dt_end", "flag"],
    )

    flags = dataset_storage.point_ebas_flags(annotations, dt_start, ["A"])

    assert flags["A"].tolist() == [(999,), (), (999,)]


def test_point_ebas_flags_with_many_codes():
    """More codes than bits in an integer: combinations compared as rows."""
    dt_start = pd.Series(pd.date_range("2023-01-01", periods=3, freq="h"))
    many = list(range(100, 170))
    annotations = pd.DataFrame(
        [(None, dt_start[0], dt_start[1], code) for code in many]
        + [("A", dt_start[1], pd.NaT, 999)],
        columns=["substance", "dt_start", "dt_end", "flag"],
    )

    flags = dataset_storage.point_ebas_flags(annotations, dt_start, ["A", "B"])

    assert flags["A"].tolist() == [tuple(many), tuple(many + [999]), ()]
    assert flags["B"].tolist() == [tuple(many), tuple(many), ()]


def test_point_ebas_flags_memory_does_not_grow_with_unflagged_points():
    """A set per point and substance took ~680 MB for a year of 10-minute data with
    60 substances; only flagged points take more than a shared empty tuple."""
    dt_start = pd.Series(pd.date_range("2023-01-01", periods=52_560, freq="10min"))
    substances = [f"S{i}" for i in range(60)]
    annotations = pd.DataFrame(
        [("S0", dt_start[5], pd.NaT, 147)],
        columns=["substance", "dt_start", "dt_end", "flag"],
    )

    tracemalloc.start()
    flags = dataset_storage.point_ebas_flags(annotations, dt_start, substances)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()

    assert flags["S0"].iloc[5] == (147,)
    assert peak < 100 * 2**20, f"{peak / 2**20:.0f} MB"


def test_export_is_in_time_order_after_a_reimport(
    admin_client: TestClient, session: Session
):
    header = "Start;End;A-Value;A-Accuracy;A-Precision;A-Flag\n"

    def import_rows(*hours: int) -> None:
        rows = "".join(
            f"2023-01-01 0{hour}:00:00;2023-01-01 0{hour + 1}:00:00;1.5;0.1;0.2;\n"
            for hour in hours
        )
        response = admin_client.post(
            "/Import/ImportCSV",
            files={
                "csvFile": ("TEST_20200101_20200102.csv", header + rows, "text/csv")
            },
            data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
        ).json()
        assert response["success"] is True, response

    import_rows(2, 3)
    import_rows(0, 1)  # earlier points, stored after the others
    dataset = session.exec(select(Dataset)).one()

    starts = _export_csv(admin_client, dataset.id).iloc[:, 0].tolist()

    assert starts == sorted(starts) and len(starts) == 4, starts


def test_csv_export_keeps_values_flagged_invalid(admin_client: TestClient, session: Session):
    """A value flagged invalid (900, 999) is written as it is, not as 9s: the
    exported file imported again (e.g. as another dataset) keeps it."""
    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag"
    rows = [
        "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;000",
        "2023-01-01 01:00:00;2023-01-01 01:30:00;2.5;0.1;0.2;000",
        "2023-01-01 02:00:00;2023-01-01 02:30:00;;;;000",
    ]

    def import_csv(name: str, content: str, date_format: str = "%Y-%m-%d %H:%M:%S"):
        return admin_client.post(
            "/Import/ImportCSV",
            files={"csvFile": (name, content, "text/csv")},
            data={"dateFormat": date_format},
        ).json()

    def values_and_flags(dataset_id: int):
        points = admin_client.get(
            "/QATool/GetTimeSeriesData", params={"dataset_id": dataset_id, "substance": "ethane"}
        ).json()
        return [(p["value"], sorted(f["value"] for f in p["flags"])) for p in points]

    assert import_csv("TEST_20200101_20200102.csv", "\n".join([header, *rows]) + "\n")["success"]
    dataset = session.exec(select(Dataset)).one()
    point_ids = [
        p["id"]
        for p in admin_client.get(
            "/QATool/GetTimeSeriesData", params={"dataset_id": dataset.id, "substance": "ethane"}
        ).json()
    ]
    assert admin_client.post(
        "/QATool/SetFlagsOnPoints", data={"pointIds": point_ids[1], "flag": 999}
    ).json()["success"]

    exported = _export_csv(admin_client, dataset.id)
    assert exported["ethane-Value"].tolist() == ["1.5", "2.5", "99"]
    assert exported["ethane-Flag"].tolist() == ["000", "999", "999"]

    # The export, imported as another dataset: the invalid value is kept, the
    # missing one stays missing
    content = admin_client.get("/ExportData/ExportCSV", params={"dataset_id": dataset.id}).text
    assert import_csv("TEST_20200101_20200103.csv", content, "%d.%m.%Y %H:%M:%S")["success"]
    copy = session.exec(select(Dataset).where(Dataset.id != dataset.id)).one()
    assert values_and_flags(copy.id) == [(1.5, []), (2.5, [999]), (None, [999])]


SINGLE_TIME_CSV = (
    "Start;End;ethane-Value;ethane-Flag\n"
    "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;000\n"
    "2023-01-01 01:00:00;;2.5;147\n"
)


def _import_single_time_csv(admin_client: TestClient, session: Session) -> Dataset:
    response = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": ("TEST_20200101_20200102.csv", SINGLE_TIME_CSV, "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    ).json()
    assert response["success"] is True, response
    return session.exec(select(Dataset)).one()


def test_csv_export_leaves_a_missing_end_time_empty(
    admin_client: TestClient, session: Session
):
    dataset = _import_single_time_csv(admin_client, session)

    lines = [
        line
        for line in admin_client.get(
            "/ExportData/ExportCSV", params={"dataset_id": dataset.id}
        ).text.splitlines()
        if not line.startswith("#")
    ]

    assert lines[1].split(";")[:2] == ["01.01.2023 00:00:00", "01.01.2023 00:30:00"]
    assert lines[2].split(";")[:2] == ["01.01.2023 01:00:00", ""]


def test_nas_export_refuses_points_without_end_time(
    admin_client: TestClient, session: Session
):
    """A NAS file needs the start and end of every sample."""
    dataset = _import_single_time_csv(admin_client, session)

    response = admin_client.get(
        "/ExportData/ExportNASAAMES", params={"dataset_id": dataset.id}
    )

    assert response.status_code == 400
    assert response.json()["message"].startswith(
        "A NAS file needs an end time for every point: 1 point(s) have none, "
        "starting at 2023-01-01 01:00:00."
    )

