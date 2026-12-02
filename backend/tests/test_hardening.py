"""Admin and auth hardening: password length, guessing the current password, the
secret key, institutions changed by imports."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from ..config import Settings
from ..login_throttle import FAILURES_PER_LOCK
from ..models import AppUser, Institution
from ..people import find_or_create_institution
from .helpers import _shown_error


def _error(client: TestClient, response) -> str:
    return _shown_error(client, response)


def test_short_passwords_are_refused(admin_client: TestClient, session: Session):
    response = admin_client.post(
        "/Authenticate/CreateUser",
        data={"username": "bob", "password": "short"},
        follow_redirects=False,
    )
    assert "at least 10 characters" in _error(admin_client, response)
    assert session.exec(select(AppUser).where(AppUser.username == "bob")).first() is None

    admin_client.post(
        "/Authenticate/CreateUser", data={"username": "carl", "password": "carl-password"}
    )
    carl_id = session.exec(select(AppUser.id).where(AppUser.username == "carl")).one()
    response = admin_client.post(
        "/Authenticate/ResetPassword",
        data={"user_id": carl_id, "new_password": "short", "confirm_password": "short"},
        follow_redirects=False,
    )
    assert "at least 10 characters" in _error(admin_client, response)

    response = admin_client.post(
        "/Authenticate/ChangePassword",
        data={"current_password": "admin", "new_password": "short", "confirm_password": "short"},
        follow_redirects=False,
    )
    assert "at least 10 characters" in _error(admin_client, response)
    # Unchanged
    signin = TestClient(admin_client.app).post(
        "/Authenticate/SignIn", data={"username": "admin", "password": "admin"}
    )
    assert signin.status_code == 200


def test_guessing_the_current_password_is_throttled(admin_client: TestClient):
    def change(current: str):
        return admin_client.post(
            "/Authenticate/ChangePassword",
            data={
                "current_password": current,
                "new_password": "new-password",
                "confirm_password": "new-password",
            },
            follow_redirects=False,
        )

    for _ in range(FAILURES_PER_LOCK):
        assert "incorrect" in _error(admin_client, change("wrong"))

    # Even the right password waits now
    assert "Too many wrong passwords" in _error(admin_client, change("admin"))


@pytest.mark.parametrize("key", [None, "", "replace-this-in-production", "change-this-secret"])
def test_no_start_without_a_secret_key(monkeypatch, key):
    monkeypatch.delenv("QA_TOOL_DEV", raising=False)
    if key is None:
        monkeypatch.delenv("QA_TOOL_SECRET_KEY", raising=False)
    else:
        monkeypatch.setenv("QA_TOOL_SECRET_KEY", key)

    with pytest.raises(RuntimeError, match="QA_TOOL_SECRET_KEY"):
        Settings()

    monkeypatch.setenv("QA_TOOL_DEV", "true")
    with pytest.warns(UserWarning, match="only for development"):
        Settings()


def test_starts_with_a_secret_key(monkeypatch):
    monkeypatch.delenv("QA_TOOL_DEV", raising=False)
    monkeypatch.setenv("QA_TOOL_SECRET_KEY", "a-long-random-value-1234")

    assert Settings().secret_key == "a-long-random-value-1234"


def test_import_does_not_change_existing_institutions(session: Session):
    existing = Institution(name="Empa", unit="Air Pollution")
    session.add(existing)
    session.commit()

    found = find_or_create_institution(
        session, {"name": "Empa", "unit": "Air Pollution", "lab_code": "XX99L"}, user_id=None
    )

    assert found.id == existing.id
    assert found.lab_code is None


def test_admins_change_their_own_password_with_the_current_one(
    admin_client: TestClient, session: Session
):
    """Not with a reset: whoever uses an admin's open session must not be able to
    take the account."""
    admin_id = session.exec(select(AppUser.id).where(AppUser.username == "admin")).one()
    response = admin_client.post(
        "/Authenticate/ResetPassword",
        data={"user_id": admin_id, "new_password": "taken-over-1", "confirm_password": "taken-over-1"},
        follow_redirects=False,
    )
    assert "Account page" in _error(admin_client, response)
    assert TestClient(admin_client.app).post(
        "/Authenticate/SignIn", data={"username": "admin", "password": "admin"}
    ).status_code == 200
    # Not offered on the page
    page = admin_client.get("/Manage/Users").text
    reset_form = page[page.index('id="resetUserSelect"'):page.index("</select>", page.index('id="resetUserSelect"'))]
    assert ">admin<" not in reset_form


def test_responses_have_the_security_headers(client: TestClient):
    for path in ("/Authenticate/SignIn", "/QATool/GetDatasets", "/static-that-does-not-exist"):
        headers = client.get(path).headers
        assert headers["content-security-policy"] == "frame-ancestors 'none'", path
        assert headers["x-frame-options"] == "DENY"
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["referrer-policy"] == "strict-origin-when-cross-origin"


def test_error_page_ignores_a_message_in_the_address(client: TestClient):
    page = client.get("/Home/Error", params={"message": "Call +41 00 000 to unlock"}).text
    assert "Call +41" not in page
    assert "An error occurred while processing your request." in page
