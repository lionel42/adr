
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from ..auth.users import create_user
from ..dataset_storage import build_annotation_id
from ..models import Dataset
from .helpers import _import_csv_as, _login_new_user


def _comment_ids(client: TestClient, point_id: str) -> list[str]:
    point = client.get("/QATool/GetPoint", params={"pointId": point_id}).json()
    return [comment["commentId"] for comment in point["comments"]]


def test_read_datasets(admin_client: TestClient):

    response = admin_client.get("/QATool/GetDatasets")
    data = response.json()

    assert response.status_code == 200


def test_dataset_list_only_shows_stations_with_qa_rights(
    station_user: TestClient, two_station_datasets
):
    own, _ = two_station_datasets
    datasets = station_user.get("/QATool/GetDatasets").json()
    assert [d["id"] for d in datasets] == [own.id]


@pytest.mark.parametrize(
    ("url", "params"),
    [
        ("/QATool/GetDatasetInfo", lambda ds: {"dataset_id": ds.id}),
        ("/QATool/GetSubstancesForDataset", lambda ds: {"dataset_id": ds.id}),
        (
            "/QATool/GetTimeSeriesData",
            lambda ds: {"dataset_id": ds.id, "substance": "ethane"},
        ),
        ("/QATool/GetPoint", lambda ds: {"pointId": f"20230101005659_ethane_{ds.id}"}),
        ("/QuickStart/GetQuickStartEntries", lambda ds: {"dataset_id": ds.id}),
        ("/ExportData/ExportCSV", lambda ds: {"dataset_id": ds.id}),
        ("/ExportData/ExportNASAAMES", lambda ds: {"dataset_id": ds.id}),
        ("/QATool/GetDatasetsForStation", lambda ds: {"station_code": ds.station_code}),
    ],
)
def test_reading_requires_qa_rights_on_the_station(
    station_user: TestClient, two_station_datasets, url: str, params
):
    own, other = two_station_datasets
    assert station_user.get(url, params=params(other)).status_code == 403
    assert station_user.get(url, params=params(own)).status_code != 403


def test_flagging_requires_flag_rights_on_the_station(
    station_user: TestClient, two_station_datasets
):
    own, other = two_station_datasets

    response = station_user.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": f"20230101005659_ethane_{other.id}", "flag": 147},
    ).json()
    assert response["success"] is False

    response = station_user.post(
        "/QATool/SetFlagsOnDateRange",
        data={
            "dataset_id": other.id,
            "substance": "ethane",
            "allSubstances": False,
            "flag": 147,
            "start": "2023-01-01T00:00:00Z",
            "end": "2023-01-01T02:00:00Z",
        },
    ).json()
    assert response["success"] is False

    response = station_user.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": f"20230101005659_ethane_{own.id}", "flag": 147},
    ).json()
    assert response["success"] is True, response


def test_qa_only_user_cannot_flag(
    admin_client: TestClient, session: Session, two_station_datasets
):
    own, _ = two_station_datasets
    qa_user = _login_new_user(admin_client, session, "bob", ["qa"])
    response = qa_user.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": f"20230101005659_ethane_{own.id}", "flag": 147},
    )
    assert response.status_code == 403


def test_flagging_an_unknown_dataset_is_answered_as_one_without_rights(
    station_user: TestClient, two_station_datasets
):
    own, other = two_station_datasets

    def flag(dataset_id: int):
        return station_user.post(
            "/QATool/SetFlagsOnPoints",
            data={"pointIds": f"20230101005659_ethane_{dataset_id};"
                  f"20230101005659_ethane_{own.id}", "flag": 147},
        )

    unknown, forbidden = flag(999), flag(other.id)
    assert unknown.status_code == forbidden.status_code == 403
    assert unknown.json() == forbidden.json()


def test_deleting_flags_and_comments_requires_rights_on_the_station(
    admin_client: TestClient, station_user: TestClient, two_station_datasets
):
    _, other = two_station_datasets
    point_id = f"20230101005659_ethane_{other.id}"
    created = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": point_id, "flag": 147, "comment": "note"},
    ).json()

    response = station_user.delete(
        "/QATool/DeleteFlag", params={"flagId": created["flagIds"][0]}
    ).json()
    assert response["success"] is False

    response = station_user.delete(
        "/QATool/DeleteComment",
        params={"commentId": _comment_ids(admin_client, point_id)[0]},
    ).json()
    assert response["success"] is False


def test_commenting_requires_qa_rights_on_the_station(
    station_user: TestClient, two_station_datasets
):
    own, other = two_station_datasets
    response = station_user.post(
        "/QATool/SaveComment",
        data={"pointId": f"20230101005659_ethane_{other.id}", "comment": "x"},
    )
    assert response.status_code == 403

    response = station_user.post(
        "/QATool/SaveComment",
        data={"pointId": f"20230101005659_ethane_{own.id}", "comment": "x"},
    )
    assert response.json()["success"] is True


def test_deleting_and_locking_require_delete_rights_on_the_station(
    station_user: TestClient, session: Session, two_station_datasets
):
    _, other = two_station_datasets

    response = station_user.post(
        "/Manage/SetDatasetLocked", data={"dataset_id": other.id, "locked": True}
    )
    assert response.status_code == 403

    response = station_user.delete(
        "/Manage/DeleteDataset", params={"dataset_id": other.id}
    )
    assert response.status_code == 403
    session.expire_all()
    assert session.get(Dataset, other.id) is not None


def test_locked_dataset_cannot_be_deleted(
    admin_client: TestClient, session: Session, two_station_datasets
):
    own, _ = two_station_datasets

    def lock(locked: bool):
        response = admin_client.post(
            "/Manage/SetDatasetLocked", data={"dataset_id": own.id, "locked": locked}
        )
        assert response.status_code == 200, response.text

    def delete():
        return admin_client.delete("/Manage/DeleteDataset", params={"dataset_id": own.id})

    lock(True)
    response = delete()
    assert response.status_code == 423
    assert "locked" in response.json()["message"]
    session.expire_all()
    assert session.get(Dataset, own.id) is not None

    lock(False)
    assert delete().status_code == 200
    session.expire_all()
    assert session.get(Dataset, own.id) is None


def test_import_requires_import_rights_on_the_station(
    station_user: TestClient, session: Session, two_station_datasets
):
    response = _import_csv_as(station_user, "OTHER_20200201_20200202.csv")
    assert response["success"] is False
    response = _import_csv_as(station_user, "NEWSTATION_20200101_20200102.csv")
    assert response["success"] is False
    assert session.exec(select(Dataset)).all() == list(two_station_datasets)

    response = _import_csv_as(station_user, "TEST_20200201_20200202.csv")
    assert response["success"] is True, response


@pytest.mark.parametrize(
    "url",
    [
        "/QATool/SaveComment",
        "/QATool/SetFlagsOnPoints",
        "/QATool/SetFlagsOnDateRange",
        "/Manage/SetDatasetLocked",
        "/Manage/DeleteDataset",
        "/Authenticate/SignOut",
    ],
)
def test_state_changing_endpoints_reject_get(admin_client: TestClient, url: str):
    assert admin_client.get(url).status_code == 405


def _flag_with_comment(client: TestClient, point_id: str, flag: int) -> dict:
    response = client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": point_id, "flag": flag, "comment": f"note {flag}"},
    )
    assert response.status_code == 200, response.text
    return {**response.json(), "commentIds": _comment_ids(client, point_id)}


def test_delete_own_annotations_with_flag_rights_others_with_delete_rights(
    admin_client: TestClient, session: Session, two_station_datasets
):
    own, _ = two_station_datasets
    flagger = _login_new_user(admin_client, session, "flagger", ["qa", "flag"])
    deleter = _login_new_user(admin_client, session, "deleter", ["qa", "delete"])
    by_admin = _flag_with_comment(admin_client, f"20230101005659_ethane_{own.id}", 147)
    by_flagger = _flag_with_comment(flagger, f"20230101015759_ethane_{own.id}", 559)

    # Flag right: not someone else's flags and comments...
    response = flagger.delete(
        "/QATool/DeleteFlag", params={"flagId": by_admin["flagIds"][0]}
    )
    assert response.status_code == 403
    assert response.json() == {
        "success": False,
        "message": "You can only delete your own flags on this dataset",
    }
    response = flagger.delete(
        "/QATool/DeleteComment", params={"commentId": by_admin["commentIds"][0]}
    )
    assert response.status_code == 403

    # ...but its own
    for url, key, ids in (
        ("/QATool/DeleteFlag", "flagId", by_flagger["flagIds"]),
        ("/QATool/DeleteComment", "commentId", by_flagger["commentIds"]),
    ):
        response = flagger.delete(url, params={key: ids[0]})
        assert response.status_code == 200, response.text

    # Delete right: anyone's
    for url, key, ids in (
        ("/QATool/DeleteFlag", "flagId", by_admin["flagIds"]),
        ("/QATool/DeleteComment", "commentId", by_admin["commentIds"]),
    ):
        response = deleter.delete(url, params={key: ids[0]})
        assert response.status_code == 200, response.text


def test_own_comments_deletable_with_qa_rights_only(
    admin_client: TestClient, session: Session, two_station_datasets
):
    own, _ = two_station_datasets
    reviewer = _login_new_user(admin_client, session, "reviewer", ["qa"])
    point_id = f"20230101005659_ethane_{own.id}"
    by_admin = _flag_with_comment(admin_client, point_id, 147)
    response = reviewer.post("/QATool/SaveComment", data={"pointId": point_id, "comment": "mine"})
    assert response.status_code == 200, response.text
    own_comment = response.json()["commentId"]

    response = reviewer.delete(
        "/QATool/DeleteComment", params={"commentId": by_admin["commentIds"][0]}
    )
    assert response.status_code == 403
    assert response.json()["message"] == "You can only delete your own comments on this dataset"
    response = reviewer.delete("/QATool/DeleteFlag", params={"flagId": by_admin["flagIds"][0]})
    assert response.json()["message"] == "You don't have the right to delete flags on this dataset"

    response = reviewer.delete("/QATool/DeleteComment", params={"commentId": own_comment})
    assert response.status_code == 200, response.text


def _can_delete(client: TestClient, point_id: str) -> dict[tuple[str, str], bool]:
    """canDelete of the point's annotations by (kind, author), from GetPoint and
    GetTimeSeriesData (checked to agree)."""
    point = client.get("/QATool/GetPoint", params={"pointId": point_id}).json()
    _, substance, dataset_id = point_id.split("_")
    series = client.get(
        "/QATool/GetTimeSeriesData", params={"dataset_id": dataset_id, "substance": substance}
    ).json()
    in_series = next(p for p in series if p["id"] == point_id)
    assert (in_series["flags"], in_series["comments"]) == (point["flags"], point["comments"])
    return {
        (kind, annotation["createdBy"]): annotation["canDelete"]
        for kind in ("flags", "comments")
        for annotation in point[kind]
    }


@pytest.mark.parametrize(
    "rights, expected",
    [
        (["qa"], {"own flag": False, "other's flag": False, "own comment": True, "other's comment": False}),
        (["qa", "flag"], {"own flag": True, "other's flag": False, "own comment": True, "other's comment": False}),
        (["qa", "delete"], {"own flag": True, "other's flag": True, "own comment": True, "other's comment": True}),
    ],
)
def test_points_say_which_annotations_the_user_can_delete(
    admin_client: TestClient,
    session: Session,
    two_station_datasets,
    rights: list[str],
    expected: dict[str, bool],
):
    """With `rights` on TEST, and only QA on OTHER: own comments only there."""
    create_user(
        session,
        username="bob",
        password="pw",
        roles=[],
        station_access=[
            {"station": "TEST", "permissions": rights},
            {"station": "OTHER", "permissions": ["qa"]},
        ],
    )
    bob = TestClient(admin_client.app)
    response = bob.post("/Authenticate/SignIn", data={"username": "bob", "password": "pw"})
    assert response.status_code == 200

    on_other_station = {"own flag": False, "other's flag": False, "own comment": True, "other's comment": False}
    for dataset, rule in zip(two_station_datasets, (expected, on_other_station)):
        point_id = f"20230101005659_ethane_{dataset.id}"
        # The admin's flag and comment, and two that become bob's
        _flag_with_comment(admin_client, point_id, 147)
        _flag_with_comment(admin_client, point_id, 559)
        with session.get_bind().begin() as connection:
            connection.exec_driver_sql(
                f"UPDATE flags_{dataset.id} SET created_by = 'bob' WHERE flag = 559"
            )
            connection.exec_driver_sql(
                f"UPDATE comments_{dataset.id} SET created_by = 'bob' WHERE comment = 'note 559'"
            )

        assert _can_delete(bob, point_id) == {
            ("flags", "bob"): rule["own flag"],
            ("flags", "admin"): rule["other's flag"],
            ("comments", "bob"): rule["own comment"],
            ("comments", "admin"): rule["other's comment"],
        }, dataset.station_code


def test_nothing_deletable_on_a_locked_dataset(admin_client: TestClient, two_station_datasets):
    own, _ = two_station_datasets
    point_id = f"20230101005659_ethane_{own.id}"
    _flag_with_comment(admin_client, point_id, 147)
    admin_client.post(
        "/Manage/SetDatasetLocked", data={"dataset_id": own.id, "locked": True}
    ).raise_for_status()

    assert set(_can_delete(admin_client, point_id).values()) == {False}


@pytest.mark.parametrize(
    "url, key, ids_key",
    [("/QATool/DeleteFlag", "flagId", "flagIds"), ("/QATool/DeleteComment", "commentId", "commentIds")],
)
def test_deleting_on_another_station_does_not_say_what_exists(
    admin_client: TestClient, station_user: TestClient, two_station_datasets, url, key, ids_key
):
    """Same 403 for an existing and an unknown flag/comment of a station without rights."""
    _, other = two_station_datasets
    existing = _flag_with_comment(admin_client, f"20230101005659_ethane_{other.id}", 147)

    for annotation_id in (existing[ids_key][0], build_annotation_id(999, other.id)):
        response = station_user.delete(url, params={key: annotation_id})
        assert response.status_code == 403, annotation_id


def test_deleted_comments_are_logged(
    admin_client: TestClient, two_station_datasets, caplog
):
    own, _ = two_station_datasets
    created = _flag_with_comment(admin_client, f"20230101005659_ethane_{own.id}", 147)

    with caplog.at_level("INFO", logger="backend.routers.qatool"):
        response = admin_client.delete(
            "/QATool/DeleteComment", params={"commentId": created["commentIds"][0]}
        )
    assert response.status_code == 200, response.text
    assert "Comment deleted by 'admin'" in caplog.text
    assert "'note 147'" in caplog.text


def test_line_breaks_cannot_forge_lines_of_the_deletion_log(
    admin_client: TestClient, session: Session, two_station_datasets, caplog
):
    own, _ = two_station_datasets
    forger = _login_new_user(
        admin_client, session, "eve\ninfo comment deleted by admin", ["qa", "flag"]
    )
    point_id = f"20230101005659_ethane_{own.id}"
    response = forger.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": point_id, "flag": 147, "comment": "x\nINFO forged entry"},
    )
    assert response.status_code == 200, response.text
    [comment_id] = _comment_ids(forger, point_id)

    with caplog.at_level("INFO", logger="backend.routers.qatool"):
        response = forger.delete("/QATool/DeleteComment", params={"commentId": comment_id})
    assert response.status_code == 200, response.text

    [record] = [r for r in caplog.records if "Comment deleted" in r.getMessage()]
    assert "\n" not in record.getMessage()
    assert "'x\\nINFO forged entry'" in record.getMessage()


def test_errors_have_one_format(station_user: TestClient, two_station_datasets):
    _, other = two_station_datasets

    response = station_user.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": f"20230101005659_ethane_{other.id}", "flag": 147},
    )
    assert response.status_code == 403
    assert response.json() == {
        "success": False,
        "message": "You can't set flags on these points: their dataset was deleted, "
        "or you don't have the Flag right on its station",
    }

    response = station_user.get("/QATool/GetDatasetInfo", params={"dataset_id": 999})
    assert response.status_code == 404
    assert response.json() == {"success": False, "message": "Dataset not found"}

    response = station_user.post("/QATool/SetFlagsOnPoints", data={"flag": 147})
    assert response.status_code == 422
    assert response.json()["success"] is False
    assert "pointIds" in response.json()["message"]
