"""Flags and comments are checked against the dataset: an unknown substance or an
empty range is refused (400) instead of stored and never shown."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from .helpers import _import_test_csv


def _range_params(dataset_id: int, **changes) -> dict:
    return {
        "dataset_id": dataset_id,
        "substance": "ethane",
        "allSubstances": False,
        "flag": 147,
        "start": "2023-01-01T00:00:00Z",
        "end": "2023-01-01T02:00:00Z",
        **changes,
    }


def _stored(session: Session, kind: str, dataset_id: int) -> int:
    return len(pd.read_sql_table(f"{kind}_{dataset_id}", con=session.get_bind()))


@pytest.mark.parametrize("end", ["2023-01-01T00:00:00Z", "2022-12-31T23:00:00Z"])
def test_range_flag_not_ending_after_its_start_is_refused(
    admin_client: TestClient, session: Session, end: str
):
    """The end is excluded: a range ending at its start would be empty."""
    dataset = _import_test_csv(admin_client, session)

    response = admin_client.post(
        "/QATool/SetFlagsOnDateRange",
        data=_range_params(dataset.id, start="2023-01-01T00:00:00Z", end=end),
    )

    assert response.status_code == 400
    assert "after the start" in response.json()["message"]
    assert _stored(session, "flags", dataset.id) == 0


def test_flag_000_is_refused(admin_client: TestClient, session: Session):
    """000 (valid) is the absence of flags: stored, it would change nothing."""
    dataset = _import_test_csv(admin_client, session)

    on_range = admin_client.post(
        "/QATool/SetFlagsOnDateRange", data=_range_params(dataset.id, flag=0)
    )
    on_points = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": f"20230101005659_ethane_{dataset.id}", "flag": 0},
    )

    for response in (on_range, on_points):
        assert response.status_code == 400
        assert "remove its flags" in response.json()["message"]
    assert _stored(session, "flags", dataset.id) == 0


@pytest.mark.parametrize(
    "end, flagged", [("2023-01-01T00:56:59Z", False), ("2023-01-01T00:57:00Z", True)]
)
def test_range_flag_excludes_its_end(
    admin_client: TestClient, session: Session, end: str, flagged: bool
):
    dataset = _import_test_csv(admin_client, session)
    point_id = f"20230101005659_ethane_{dataset.id}"

    response = admin_client.post(
        "/QATool/SetFlagsOnDateRange", data=_range_params(dataset.id, end=end)
    )
    assert response.json()["success"] is True

    point = admin_client.get("/QATool/GetPoint", params={"pointId": point_id}).json()
    assert [f["value"] for f in point["flags"]] == ([147] if flagged else [])


def test_range_flag_on_unknown_substance_is_refused(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)

    response = admin_client.post(
        "/QATool/SetFlagsOnDateRange",
        data=_range_params(dataset.id, substance="unobtainium", comment="x"),
    )

    assert response.status_code == 400
    assert "unobtainium" in response.json()["message"]
    assert _stored(session, "flags", dataset.id) == 0
    assert _stored(session, "comments", dataset.id) == 0


def test_range_flag_on_all_substances_ignores_the_substance(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)

    response = admin_client.post(
        "/QATool/SetFlagsOnDateRange",
        data=_range_params(dataset.id, substance="anything", allSubstances=True),
    )

    assert response.json()["success"] is True


@pytest.mark.parametrize("flag_all_substances", [False, True])
def test_point_flags_on_unknown_substance(
    admin_client: TestClient, session: Session, flag_all_substances: bool
):
    """Refused, unless flagging all substances (the substance isn't stored then)."""
    dataset = _import_test_csv(admin_client, session)
    point_ids = f"20230101005659_ethane_{dataset.id};20230101005659_unobtainium_{dataset.id}"

    response = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": point_ids, "flag": 147, "flagAllSubstances": flag_all_substances},
    )

    if flag_all_substances:
        assert response.json()["success"] is True
    else:
        assert response.status_code == 400
        assert _stored(session, "flags", dataset.id) == 0


def test_comment_on_unknown_substance_is_refused(admin_client: TestClient, session: Session):
    dataset = _import_test_csv(admin_client, session)

    response = admin_client.post(
        "/QATool/SaveComment",
        data={"pointId": f"20230101005659_unobtainium_{dataset.id}", "comment": "x"},
    )

    assert response.status_code == 400
    assert _stored(session, "comments", dataset.id) == 0

    ok = admin_client.post(
        "/QATool/SaveComment",
        data={"pointId": f"20230101005659_ethane_{dataset.id}", "comment": "x"},
    )
    assert ok.json()["success"] is True


@pytest.mark.parametrize("comment", ["", "  \n "])
def test_empty_comment_is_refused(admin_client: TestClient, session: Session, comment: str):
    dataset = _import_test_csv(admin_client, session)

    response = admin_client.post(
        "/QATool/SaveComment",
        data={"pointId": f"20230101005659_ethane_{dataset.id}", "comment": comment},
    )

    assert response.status_code == 400
    assert _stored(session, "comments", dataset.id) == 0
