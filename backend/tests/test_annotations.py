from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session

from ..routers.qatool import _collect_annotations
from .. import dataset_storage
from .helpers import _import_test_csv


def _make_annotations_df(rows: list[dict], value_col: str) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    if df.empty:
        df = pd.DataFrame(
            columns=["id", "dt_start", "dt_end", value_col, "dt_created", "created_by"]
        )
    if "id" not in df.columns:
        df["id"] = range(1, len(df) + 1)
    if "dt_created" not in df.columns:
        df["dt_created"] = pd.NaT
    if "created_by" not in df.columns:
        df["created_by"] = None
    df["dt_start"] = pd.to_datetime(df["dt_start"])
    df["dt_end"] = pd.to_datetime(df["dt_end"])
    return df


@pytest.mark.parametrize(
    ("value_col", "id_key", "value_key", "annotations", "expected_values"),
    [
        (
            "flag",
            "flagId",
            "value",
            [{"dt_start": "2020-01-01 01:00:00", "dt_end": None, "flag": 2}],
            [[], [2], []],
        ),
        (
            "comment",
            "commentId",
            "text",
            [{"dt_start": "2020-01-01 01:00:00", "dt_end": None, "comment": "review"}],
            [[], ["review"], []],
        ),
    ],
)
def test_collect_annotations_applies_single_point_annotation(
    value_col: str,
    id_key: str,
    value_key: str,
    annotations: list[dict],
    expected_values: list[list[object]],
):
    datetimes = pd.to_datetime(
        [
            "2020-01-01 00:00:00",
            "2020-01-01 01:00:00",
            "2020-01-01 02:00:00",
        ]
    )
    df_annotations = _make_annotations_df(annotations, value_col)

    result = _collect_annotations(
        pd.Index(datetimes), df_annotations, 1, value_col, id_key, value_key
    )

    assert [[r[value_key] for r in point] for point in result] == expected_values
    assert result[1][0][id_key] == "1_1"


def test_collect_annotations_applies_ranges_inclusively():
    datetimes = pd.to_datetime(
        [
            "2020-01-01 00:00:00",
            "2020-01-01 01:00:00",
            "2020-01-01 02:00:00",
            "2020-01-01 03:00:00",
        ]
    )
    df_annotations = _make_annotations_df(
        [{"dt_start": datetimes[1], "dt_end": datetimes[2], "flag": 7}], "flag"
    )

    result = _collect_annotations(
        pd.Index(datetimes), df_annotations, 1, "flag", "flagId", "value"
    )

    assert [[r["value"] for r in point] for point in result] == [[], [7], [7], []]


def test_collect_annotations_skips_single_point_outside_dt(caplog):
    datetimes = pd.to_datetime(["2020-01-01 00:00:00", "2020-01-01 01:00:00"])
    df_annotations = _make_annotations_df(
        [
            {"dt_start": "2020-01-01 01:00:00", "dt_end": None, "flag": 2},
            {"dt_start": "2020-01-01 02:00:00", "dt_end": None, "flag": 7},
        ],
        "flag",
    )

    result = _collect_annotations(
        datetimes, df_annotations, 1, "flag", "flagId", "value"
    )

    assert [[r["value"] for r in point] for point in result] == [[], [2]]
    assert "1 flag(s) without a data point" in caplog.text
    assert "2020-01-01 02:00:00" in caplog.text


def test_collect_annotations_rejects_unsorted_data_times():
    datetimes = pd.to_datetime(["2020-01-01 01:00:00", "2020-01-01 00:00:00"])
    df_annotations = _make_annotations_df([], "flag")

    with pytest.raises(ValueError, match="sorted"):
        _collect_annotations(datetimes, df_annotations, 1, "flag", "flagId", "value")


def test_time_series_is_sorted_after_a_reimport(admin_client: TestClient):
    """SQLite returns rows in insertion order: a re-import appends replaced rows."""
    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag\n"
    rows = [
        f"2023-01-01 0{hour}:00:00;2023-01-01 0{hour}:30:00;{hour}.5;0.1;0.2;000\n"
        for hour in range(3)
    ]

    def import_rows(content: str):
        response = admin_client.post(
            "/Import/ImportCSV",
            files={
                "csvFile": ("TEST_20200101_20200102.csv", content.encode(), "text/csv")
            },
            data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
        ).json()
        assert response["success"] is True, response

    import_rows(header + "".join(rows))
    import_rows(header + rows[0])  # replaces the first row

    points = admin_client.get(
        "/QATool/GetTimeSeriesData", params={"dataset_id": 1, "substance": "ethane"}
    ).json()
    assert [p["value"] for p in points] == [0.5, 1.5, 2.5]


def test_collect_annotations_rejects_duplicate_data_times():
    timestamp = pd.Timestamp("2020-01-01 00:00:00")
    datetimes = pd.DatetimeIndex([timestamp, timestamp])
    df_annotations = _make_annotations_df([], "flag")

    with pytest.raises(
        ValueError,
        match=r"Data contains duplicate timestamp\(s\)",
    ):
        _collect_annotations(datetimes, df_annotations, 1, "flag", "flagId", "value")


@pytest.mark.parametrize(
    ("value_col", "id_key", "value_key", "values"),
    [
        ("flag", "flagId", "value", [5, 3]),
        ("comment", "commentId", "text", ["first", "second"]),
    ],
)
def test_collect_annotations_keeps_all_duplicate_single_points(
    value_col: str, id_key: str, value_key: str, values: list[object]
):
    datetimes = pd.to_datetime(["2020-01-01 00:00:00", "2020-01-01 01:00:00"])
    df_annotations = _make_annotations_df(
        [
            {"dt_start": datetimes[0], "dt_end": None, value_col: values[0]},
            {"dt_start": datetimes[0], "dt_end": None, value_col: values[1]},
        ],
        value_col,
    )

    result = _collect_annotations(
        datetimes, df_annotations, 1, value_col, id_key, value_key
    )

    assert [r[value_key] for r in result[0]] == values
    assert result[1] == []


def test_set_flags_on_points_does_not_duplicate_identical_flag(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    point_id = f"20230101005659_ethane_{dataset.id}"

    first = admin_client.post(
        "/QATool/SetFlagsOnPoints", data={"pointIds": point_id, "flag": 147}
    ).json()
    second = admin_client.post(
        "/QATool/SetFlagsOnPoints", data={"pointIds": point_id, "flag": 147}
    ).json()

    assert (
        first["flagIds"] == second["flagIds"]
    ), "Setting the same flag twice should reuse the existing row"

    flags_df = pd.read_sql_table(f"flags_{dataset.id}", con=session.get_bind())
    assert len(flags_df) == 1, "Identical flag must not be inserted twice"

    # A different flag value on the same point is a distinct annotation, not a duplicate
    third = admin_client.post(
        "/QATool/SetFlagsOnPoints", data={"pointIds": point_id, "flag": 999}
    ).json()
    assert third["flagIds"] != first["flagIds"]

    flags_df_after = pd.read_sql_table(f"flags_{dataset.id}", con=session.get_bind())
    assert len(flags_df_after) == 2


def test_set_flags_on_date_range_does_not_duplicate_identical_flag(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)

    params = {
        "dataset_id": dataset.id,
        "substance": "ethane",
        "allSubstances": False,
        "flag": 147,
        "start": "2023-01-01T00:00:00Z",
        "end": "2023-01-01T02:00:00Z",
    }
    first = admin_client.post("/QATool/SetFlagsOnDateRange", data=params).json()
    assert first["success"] is True, first
    second = admin_client.post("/QATool/SetFlagsOnDateRange", data=params).json()
    assert second["success"] is True, second

    assert first["flagId"] == second["flagId"]

    flags_df = pd.read_sql_table(f"flags_{dataset.id}", con=session.get_bind())
    assert len(flags_df) == 1, "Identical range flag must not be inserted twice"


def test_set_flag_and_comment_on_point_then_read_them_back(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    point_id = f"20230101005659_ethane_{dataset.id}"

    response = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": point_id, "flag": 147, "comment": "below detection limit"},
    )
    body = response.json()
    assert body["success"] is True, body
    assert len(body["flagIds"]) == 1

    points = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "ethane"},
    ).json()
    point = next(p for p in points if p["id"] == point_id)

    assert [f["value"] for f in point["flags"]] == [147]
    assert point["flags"][0]["createdBy"] == "admin"
    assert point["flags"][0]["flagId"] == body["flagIds"][0]
    assert [c["text"] for c in point["comments"]] == ["below detection limit"]


def test_get_point_ignores_other_points_flags_on_same_substance(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)

    other_point_id = f"20230101015759_ethane_{dataset.id}"
    target_point_id = f"20230101005659_ethane_{dataset.id}"

    # Flag a different point on the same substance/dataset - GetPoint for the
    # *other* point must not choke on this unrelated single-point annotation.
    flag_response = admin_client.post(
        "/QATool/SetFlagsOnPoints", data={"pointIds": other_point_id, "flag": 147}
    ).json()
    assert flag_response["success"] is True, flag_response

    point = admin_client.get(
        "/QATool/GetPoint", params={"pointId": target_point_id}
    ).json()
    assert point["flags"] == []

    other_point = admin_client.get(
        "/QATool/GetPoint", params={"pointId": other_point_id}
    ).json()
    assert [f["value"] for f in other_point["flags"]] == [147]


def test_delete_flag_leaves_an_audit_comment(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    point_id = f"20230101005659_ethane_{dataset.id}"

    set_response = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": point_id, "flag": 147},
    ).json()
    flag_id = set_response["flagIds"][0]

    delete_response = admin_client.delete(
        "/QATool/DeleteFlag", params={"flagId": flag_id}
    )
    assert delete_response.json()["success"] is True, delete_response.json()

    point = admin_client.get("/QATool/GetPoint", params={"pointId": point_id}).json()

    assert point["flags"] == []
    assert len(point["comments"]) == 1
    audit_comment = point["comments"][0]["text"]
    assert "Flag 147 removed" in audit_comment


def test_delete_comment_requires_delete_permission(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    point_id = f"20230101005659_ethane_{dataset.id}"

    save_response = admin_client.post(
        "/QATool/SaveComment", data={"pointId": point_id, "comment": "note"}
    ).json()
    comment_id = save_response["commentId"]

    delete_response = admin_client.delete(
        "/QATool/DeleteComment", params={"commentId": comment_id}
    )
    assert delete_response.json()["success"] is True, delete_response.json()

    point = admin_client.get("/QATool/GetPoint", params={"pointId": point_id}).json()
    assert point["comments"] == []


def test_lock_dataset_blocks_flags_comments_and_reimport(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    point_id = f"20230101005659_ethane_{dataset.id}"

    lock_response = admin_client.post(
        "/Manage/SetDatasetLocked",
        data={"dataset_id": dataset.id, "locked": True},
    )
    assert lock_response.json()["success"] is True, lock_response.json()
    session.refresh(dataset)
    assert dataset.locked is True

    flag_response = admin_client.post(
        "/QATool/SetFlagsOnPoints", data={"pointIds": point_id, "flag": 147}
    )
    assert flag_response.status_code == 423
    assert flag_response.json()["success"] is False
    assert "locked" in flag_response.json()["message"].lower()

    comment_response = admin_client.post(
        "/QATool/SaveComment", data={"pointId": point_id, "comment": "note"}
    )
    assert comment_response.status_code == 423

    test_file = Path(__file__).parent / "test_files" / "TEST_20200101_20200102.csv"
    reimport_response = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": (test_file.name, test_file.read_bytes(), "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    )
    assert reimport_response.status_code == 423
    assert "locked" in reimport_response.json()["message"].lower()

    unlock_response = admin_client.post(
        "/Manage/SetDatasetLocked",
        data={"dataset_id": dataset.id, "locked": False},
    )
    assert unlock_response.json()["success"] is True, unlock_response.json()
    session.refresh(dataset)
    assert dataset.locked is False

    flag_response_after_unlock = admin_client.post(
        "/QATool/SetFlagsOnPoints", data={"pointIds": point_id, "flag": 147}
    ).json()
    assert flag_response_after_unlock["success"] is True, flag_response_after_unlock


@pytest.mark.parametrize("substance", ["ethane", "a b+c&d"])
def test_point_id_round_trip(substance: str):
    dt = datetime(2023, 1, 1, 0, 56, 59)
    point = dataset_storage.PointId(dt, substance, 12)
    assert str(point) == f"20230101005659_{substance}_12"
    assert dataset_storage.PointId.parse(str(point)) == point


@pytest.mark.parametrize("point_id", ["20230101005659", "20230101005659_12", "x_y_1"])
def test_invalid_point_ids(point_id: str):
    with pytest.raises(ValueError):
        dataset_storage.PointId.parse(point_id)


def _count_queries(session: Session, action) -> int:
    count = 0

    def count_query(*args):
        nonlocal count
        count += 1

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", count_query)
    try:
        action()
    finally:
        event.remove(engine, "before_cursor_execute", count_query)
    return count


def test_flag_points_uses_few_queries(admin_client: TestClient, session: Session):
    dataset = _import_test_csv(admin_client, session)
    now = datetime(2024, 1, 1)

    def flag(count: int, start: int) -> None:
        points = [("ethane", start + 60 * i) for i in range(count)]
        dataset_storage.flag_points(
            session, dataset.id, points, 147, "note", "admin", now
        )

    few = _count_queries(session, lambda: flag(3, 0))
    many = _count_queries(session, lambda: flag(1000, 10_000_000))
    assert 0 < few == many


def test_flag_points_keeps_existing_flags(admin_client: TestClient, session: Session):
    dataset = _import_test_csv(admin_client, session)
    now = datetime(2024, 1, 1)

    def flag(points, value=147):
        return dataset_storage.flag_points(
            session, dataset.id, points, value, "", "admin", now
        )

    [first] = flag([("ethane", 100)])
    ids = flag([("ethane", 200), ("ethane", 100), ("ethane", 200), (None, 100)])
    # In order, the existing flag kept, the same point twice gets one flag, and a
    # flag on all substances is another flag
    assert ids[1] == first
    assert ids[0] == ids[2]
    assert len({first, ids[0], ids[3]}) == 3
    # Another value is another flag
    assert flag([("ethane", 100)], value=559) != [first]


def test_flagging_all_substances_comments_each_time_once(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    # Two substances at the same time: both are the same point for all substances
    point_ids = [f"20230101005659_{name}_{dataset.id}" for name in ("ethane", "ethene")]

    response = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={
            "pointIds": ";".join(point_ids),
            "flag": 147,
            "comment": "note",
            "flagAllSubstances": "true",
        },
    ).json()

    assert response["success"] is True, response
    for data_type in (dataset_storage.DataType.FLAG, dataset_storage.DataType.COMMENT):
        annotations = dataset_storage.get_annotations(
            session, dataset.id, data_type=data_type
        )
        assert len(annotations) == 1, data_type
        assert annotations["substance"].isna().all()


def test_get_point_is_the_time_series_point(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    point_id = f"20230101005659_ethane_{dataset.id}"
    admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": point_id, "flag": 147, "comment": "note"},
    )

    series = admin_client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "ethane"},
    ).json()
    point = admin_client.get("/QATool/GetPoint", params={"pointId": point_id}).json()

    assert point["startTime"] == "2023-01-01T00:56:59Z"
    expected = next(p for p in series if p["id"] == point_id)
    assert {key: point[key] for key in expected} == expected
    assert point["dataset"]["id"] == dataset.id


def test_qa_tool_page_has_the_ebas_flag_validity(admin_client: TestClient):
    page = admin_client.get("/QATool")
    assert page.status_code == 200
    # For the "Valid" filter of the plots
    assert '"147": "V"' in page.text
    assert '"685": "I"' in page.text
