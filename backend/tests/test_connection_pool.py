"""The data reads must use the request session's connection, not a second one from
the pool: with a limited pool, concurrent requests each holding one connection and
waiting for another would all time out (the other tests use a single StaticPool
connection, where this can't show)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import QueuePool
from sqlmodel import Session, SQLModel, create_engine

from ..auth.users import ensure_auth_initialized
from ..db import get_db
from ..main import app
from .helpers import _import_test_csv


@pytest.fixture(name="one_connection_client")
def one_connection_client_fixture(tmp_path):
    # A pool of exactly one connection: a second checkout times out quickly
    engine = create_engine(
        f"sqlite:///{tmp_path / 'pool.db'}",
        connect_args={"check_same_thread": False},
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        pool_timeout=2,
    )
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session:
        ensure_auth_initialized(session)
        app.dependency_overrides[get_db] = lambda: session
        client = TestClient(app)
        response = client.post(
            "/Authenticate/SignIn", data={"username": "admin", "password": "admin"}
        )
        assert response.status_code == 200, response.content
        yield client, session
        app.dependency_overrides.clear()
    engine.dispose()


def test_reads_need_only_the_session_connection(one_connection_client):
    client, session = one_connection_client
    dataset = _import_test_csv(client, session)
    point_id = f"20230101005659_ethane_{dataset.id}"

    flagged = client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": point_id, "flag": "147", "comment": "pool test"},
    )
    assert flagged.status_code == 200, flagged.text

    series = client.get(
        "/QATool/GetTimeSeriesData",
        params={"dataset_id": dataset.id, "substance": "ethane"},
    )
    assert series.status_code == 200, series.text
    assert len(series.json()) > 0

    point = client.get("/QATool/GetPoint", params={"pointId": point_id})
    assert point.status_code == 200, point.text
    assert [f["value"] for f in point.json()["flags"]] == [147]

    export = client.get("/ExportData/ExportCSV", params={"dataset_id": dataset.id})
    assert export.status_code == 200, export.text
