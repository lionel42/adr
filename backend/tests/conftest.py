import os

# The test client talks plain HTTP, so the session cookie must not be HTTPS-only.
# Set before the app (and its settings) are imported by the tests.
os.environ.setdefault("QA_TOOL_HTTPS_ONLY", "false")
# The tests use the placeholder secret key
os.environ.setdefault("QA_TOOL_DEV", "true")
# The tests sign in as admin/admin
os.environ.setdefault("QA_TOOL_DEFAULT_ADMIN_PASSWORD", "admin")


import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from ..auth import passwords, users
from ..models import Dataset
from ..db import get_db
from ..login_throttle import login_throttle
from ..main import app
from ..auth.users import ensure_auth_initialized
from .helpers import _import_csv_as, _login_new_user


@pytest.fixture(autouse=True)
def _fast_password_hashing(monkeypatch: pytest.MonkeyPatch):
    """Hash with few iterations: the real count makes the tests twice as slow.
    (Hashes store their count, so they still verify.)"""
    monkeypatch.setattr(passwords, "ITERATIONS", 1_000)
    # The dummy hash for unknown user names was made at import, with the real count
    monkeypatch.setattr(users, "UNKNOWN_USER_HASH", passwords.PasswordHash.create("x"))


@pytest.fixture(autouse=True)
def _reset_login_throttle():
    """Failed sign-ins of one test must not block the next ones."""
    login_throttle.clear()
    yield
    login_throttle.clear()


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session:
        # Add an admin user for testing
        ensure_auth_initialized(session)
        yield session


@pytest.fixture(name="client")
def client_fixture(session: Session):
    def get_session_override():
        return session

    app.dependency_overrides[get_db] = get_session_override
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


@pytest.fixture(name="admin_client")
def admin_client_fixture(session: Session):
    def get_session_override():
        return session

    app.dependency_overrides[get_db] = get_session_override
    client = TestClient(app)

    # Log the client as admin
    response = client.post(
        "/Authenticate/SignIn", data={"username": "admin", "password": "admin"}
    )
    # Successful login gets redirected
    assert response.status_code == 200, f"Admin login failed: {response.content}"

    yield client
    app.dependency_overrides.clear()


@pytest.fixture(name="two_station_datasets")
def two_station_datasets_fixture(
    admin_client: TestClient, session: Session
) -> tuple[Dataset, Dataset]:
    assert _import_csv_as(admin_client, "TEST_20200101_20200102.csv")["success"]
    assert _import_csv_as(admin_client, "OTHER_20200101_20200102.csv")["success"]
    own = session.exec(select(Dataset).where(Dataset.station_code == "TEST")).one()
    other = session.exec(select(Dataset).where(Dataset.station_code == "OTHER")).one()
    return own, other


@pytest.fixture(name="station_user")
def station_user_fixture(
    admin_client: TestClient, session: Session, two_station_datasets
) -> TestClient:
    return _login_new_user(
        admin_client, session, "alice", ["qa", "flag", "delete", "import"]
    )
