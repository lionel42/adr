"""Malformed input gives a client error (4xx), not a server error (500)."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from ..dataset_storage import COMMENT_MAX_LENGTH
from .helpers import _import_test_csv

BAD_POINT_IDS = [
    "nonsense",
    "20230101005659_ethane_notanumber",
    "2023010100_ethane_1",
    "20230101005659_eth_ane_1",
]


@pytest.mark.parametrize("point_id", BAD_POINT_IDS)
def test_bad_point_ids(admin_client: TestClient, session: Session, point_id: str):
    dataset = _import_test_csv(admin_client, session)
    good_id = f"20230101005659_ethane_{dataset.id}"

    responses = [
        admin_client.get("/QATool/GetPoint", params={"pointId": point_id}),
        admin_client.post(
            "/QATool/SaveComment", data={"pointId": point_id, "comment": "x"}
        ),
        # One bad id among good ones
        admin_client.post(
            "/QATool/SetFlagsOnPoints",
            data={"pointIds": f"{good_id};{point_id}", "flag": 147},
        ),
    ]
    for response in responses:
        assert response.status_code == 400, (response.request.url, response.text)
        assert "Invalid point id" in response.json()["message"]

    # Nothing was flagged
    point = admin_client.get("/QATool/GetPoint", params={"pointId": good_id}).json()
    assert point["flags"] == []


@pytest.mark.parametrize("institution_id", ["abc", "1.5", "-1", "999"])
def test_bad_institution_id(admin_client: TestClient, institution_id: str):
    admin_client.post("/Authenticate/AddStation", data={"code": "TEST"})
    response = admin_client.post(
        "/Authenticate/SetStationInstitution",
        data={"code": "TEST", "institution_id": institution_id},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/Manage/Stations"
    assert "Unknown station or institution" in admin_client.get("/Manage/Stations").text


def test_import_csv_without_file_name(admin_client: TestClient):
    response = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": ("", b"a,b\n1,2\n", "text/csv")},
    )
    assert 400 <= response.status_code < 500, response.text


@pytest.mark.parametrize(
    "url, field, length",
    [
        ("/People/SavePerson", "first_name", 128),
        ("/People/SavePerson", "orcid", 32),
        ("/People/SaveInstitution", "city", 128),
        ("/People/SaveInstitution", "lab_code", 16),
    ],
)
def test_too_long_values_are_refused(admin_client: TestClient, url, field, length):
    """As long as the database column (MySQL would refuse it: a 500)."""
    values = {"first_name": "Ada", "last_name": "Lovelace", "name": "Empa"}

    too_long = admin_client.post(url, json={**values, field: "x" * (length + 1)})
    assert too_long.status_code == 422
    assert field in too_long.json()["message"]
    assert admin_client.post(url, json={**values, field: "x" * length}).status_code != 422


def test_too_long_comments_are_refused(admin_client: TestClient, session: Session):
    dataset = _import_test_csv(admin_client, session)
    point_id = f"20230101005659_ethane_{dataset.id}"

    def comment(text: str):
        return admin_client.post(
            "/QATool/SaveComment", data={"pointId": point_id, "comment": text}
        )

    assert comment("x" * (COMMENT_MAX_LENGTH + 1)).status_code == 422
    # The most bytes a comment can have (4 per character) fit a MySQL TEXT
    assert comment("😀" * COMMENT_MAX_LENGTH).status_code == 200
    assert len(("😀" * COMMENT_MAX_LENGTH).encode()) <= 65535
    response = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": point_id, "flag": 147, "comment": "x" * (COMMENT_MAX_LENGTH + 1)},
    )
    assert response.status_code == 422


def test_values_the_database_refuses_are_a_client_error(
    admin_client: TestClient, monkeypatch
):
    """E.g. a metadata value longer than its column (MySQL strict mode)."""
    from sqlalchemy.exc import DataError

    from ..routers import people

    def refuse(*args, **kwargs):
        raise DataError(
            "UPDATE person SET ...", {}, Exception("Data too long for column 'x'")
        )

    monkeypatch.setattr(people, "save_person", refuse)
    response = admin_client.post(
        "/People/SavePerson", json={"first_name": "Ada", "last_name": "Lovelace"}
    )

    assert response.status_code == 400
    assert "too long" in response.json()["message"]
    assert "UPDATE" not in response.json()["message"]


def test_too_long_station_metadata_is_shown_on_the_page(
    admin_client: TestClient, session: Session
):
    _import_test_csv(admin_client, session)

    response = admin_client.post(
        "/Manage/SaveStationMetadata", data={"code": "TEST", "station_name": "x" * 5000}
    )

    assert response.status_code == 200
    assert "can have at most 4096 characters" in response.text
