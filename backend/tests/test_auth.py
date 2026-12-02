import base64
from datetime import UTC, datetime, timedelta
import json

import itsdangerous
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from ..models import AppUser
from ..auth import sessions as auth_sessions
from ..auth.users import create_user
from ..config import Settings, settings


def _sign_in(client: TestClient, return_url: str) -> str:
    response = client.post(
        "/Authenticate/SignIn",
        data={"username": "admin", "password": "admin", "ReturnUrl": return_url},
        follow_redirects=False,
    )
    assert response.status_code == 303
    return response.headers["location"]


def _user_id(session: Session, username: str) -> int:
    return session.exec(select(AppUser).where(AppUser.username == username)).one().id


def _shift_clock(monkeypatch: pytest.MonkeyPatch, delta: timedelta) -> None:
    """Make the session code see the current time + delta."""

    class ShiftedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + delta

    monkeypatch.setattr(auth_sessions, "datetime", ShiftedDatetime)


def test_admin_user_in_db(session: Session):

    user = session.get(AppUser, 1)
    assert user is not None, "Admin user should exist in the database"
    assert user.username == "admin", "Admin user should have username 'admin'"


def test_admin_client_login(admin_client: TestClient):
    # The admin_client fixture already logs in, so we just need to check if it works
    response = admin_client.get("/Authenticate/IsAdmin")
    assert (
        response.json()["is_admin"] is True
    ), "Admin client should be logged in as admin"


def test_client_login_not_admin(client: TestClient):
    response = client.get("/Authenticate/IsAdmin")
    assert (
        response.json()["is_admin"] is False
    ), "Regular client should not be logged in as admin"


def test_help_page_accessible_without_signin(client: TestClient):
    response = client.get("/Help")
    assert (
        response.status_code == 200
    ), f"Help page should be public: {response.content}"
    # The user guide (docs/user-guide), a tab per file
    assert 'data-bs-target="#import"' in response.text
    assert "<table>" in response.text


def test_quickstart_page_requires_signin(client: TestClient):
    response = client.get("/QuickStart", follow_redirects=False)
    assert response.status_code in (302, 303, 307)


def test_account_page_requires_signin(client: TestClient):
    response = client.get("/Authenticate/Account", follow_redirects=False)
    assert response.status_code == 303
    assert "/Authenticate/SignIn" in response.headers["location"]


def test_account_page_shows_user_info(admin_client: TestClient):
    response = admin_client.get("/Authenticate/Account")
    assert response.status_code == 200
    assert "admin" in response.text
    assert "Change password" in response.text


def test_change_password(admin_client: TestClient, client: TestClient):
    response = admin_client.post(
        "/Authenticate/ChangePassword",
        data={
            "current_password": "wrong",
            "new_password": "new-secret",
            "confirm_password": "new-secret",
        },
        follow_redirects=False,
    )
    assert response.headers["location"] == "/Authenticate/Account"

    response = admin_client.post(
        "/Authenticate/ChangePassword",
        data={
            "current_password": "admin",
            "new_password": "new-secret",
            "confirm_password": "new-secret",
        },
        follow_redirects=False,
    )
    assert response.headers["location"].endswith("password_changed=1")

    old_login = client.post(
        "/Authenticate/SignIn", data={"username": "admin", "password": "admin"}
    )
    assert old_login.status_code == 401
    new_login = client.post(
        "/Authenticate/SignIn", data={"username": "admin", "password": "new-secret"}
    )
    assert new_login.status_code == 200


def test_admin_reset_password(admin_client: TestClient, session: Session):
    admin_client.post(
        "/Authenticate/CreateUser", data={"username": "bob", "password": "first-password"}
    )
    bob = session.exec(select(AppUser).where(AppUser.username == "bob")).one()

    response = admin_client.post(
        "/Authenticate/ResetPassword",
        data={
            "user_id": bob.id,
            "new_password": "second-password",
            "confirm_password": "second-password",
        },
        follow_redirects=False,
    )
    assert response.headers["location"].endswith("password_reset=1")

    bob_client = TestClient(admin_client.app)
    login = bob_client.post(
        "/Authenticate/SignIn", data={"username": "bob", "password": "second-password"}
    )
    assert login.status_code == 200


def test_reset_password_requires_admin(client: TestClient):
    response = client.post(
        "/Authenticate/ResetPassword",
        data={"user_id": 1, "new_password": "x", "confirm_password": "x"},
    )
    assert response.status_code == 401


def test_admin_can_promote_and_demote_user(admin_client: TestClient, session: Session):
    admin_client.post(
        "/Authenticate/CreateUser", data={"username": "carol", "password": "carol-password"}
    )
    carol = session.exec(select(AppUser).where(AppUser.username == "carol")).one()

    response = admin_client.post(
        "/Authenticate/SetUserAdmin",
        data={"user_id": carol.id, "is_admin_user": "on"},
        follow_redirects=False,
    )
    assert response.headers["location"].endswith("admin_updated=1")

    carol_client = TestClient(admin_client.app)
    carol_client.post(
        "/Authenticate/SignIn", data={"username": "carol", "password": "carol-password"}
    )
    assert carol_client.get("/Authenticate/IsAdmin").json()["is_admin"] is True

    response = admin_client.post(
        "/Authenticate/SetUserAdmin",
        data={"user_id": carol.id},
        follow_redirects=False,
    )
    assert response.headers["location"].endswith("admin_updated=1")

    carol_client.post(
        "/Authenticate/SignIn", data={"username": "carol", "password": "carol-password"}
    )
    assert carol_client.get("/Authenticate/IsAdmin").json()["is_admin"] is False


def test_admin_cannot_demote_self(admin_client: TestClient, session: Session):
    admin = session.exec(select(AppUser).where(AppUser.username == "admin")).one()
    response = admin_client.post(
        "/Authenticate/SetUserAdmin",
        data={"user_id": admin.id},
        follow_redirects=False,
    )
    assert response.headers["location"] == "/Manage/Users"
    assert admin_client.get("/Authenticate/IsAdmin").json()["is_admin"] is True


def test_set_user_admin_requires_admin(client: TestClient):
    response = client.post(
        "/Authenticate/SetUserAdmin", data={"user_id": 1, "is_admin_user": "on"}
    )
    assert response.status_code == 401


def test_sign_out_with_post(admin_client: TestClient):
    response = admin_client.post("/Authenticate/SignOut", follow_redirects=False)
    assert response.status_code == 303
    assert admin_client.get("/Authenticate/IsAdmin").json()["is_admin"] is False


@pytest.mark.parametrize(
    "return_url",
    [
        "https://evil.example/login",
        "//evil.example/login",
        "/\\evil.example/login",
        "/\t/evil.example/login",
        "javascript:alert(1)",
        "evil.example",
    ],
)
def test_sign_in_does_not_redirect_to_other_sites(client: TestClient, return_url: str):
    assert _sign_in(client, return_url) == "/Home/Index"


def test_sign_in_redirects_back_to_the_requested_page(client: TestClient):
    assert _sign_in(client, "/QATool?preselectDatasets=1@ethane") == (
        "/QATool?preselectDatasets=1@ethane"
    )


def test_sign_in_page_link_keeps_the_query_string(client: TestClient):
    response = client.get("/QATool?preselectDatasets=1@ethane", follow_redirects=False)
    assert response.headers["location"] == (
        "/Authenticate/SignIn?ReturnUrl=%2FQATool%3FpreselectDatasets%3D1%40ethane"
    )


def test_plain_text_password_in_database_is_not_accepted(
    client: TestClient, session: Session
):
    session.add(
        AppUser(
            username="legacy",
            password_hash="secret",
            is_active=True,
            created_at=datetime.now(UTC),
        )
    )
    session.commit()

    response = client.post(
        "/Authenticate/SignIn", data={"username": "legacy", "password": "secret"}
    )
    assert response.status_code == 401


def test_revoked_station_rights_apply_without_signing_in_again(
    admin_client: TestClient, station_user: TestClient, session: Session
):
    assert station_user.get("/QATool/GetDatasets").status_code == 200

    admin_client.post(
        "/Authenticate/UpdateUserAccess",
        data={"user_id": _user_id(session, "alice"), "station_access": "[]"},
    )
    assert station_user.get("/QATool/GetDatasets").status_code == 403


def test_removed_admin_rights_apply_without_signing_in_again(
    admin_client: TestClient, session: Session
):
    admin_client.post(
        "/Authenticate/CreateUser",
        data={"username": "carol", "password": "carol-password", "is_admin_user": "on"},
    )
    carol_client = TestClient(admin_client.app)
    carol_client.post(
        "/Authenticate/SignIn", data={"username": "carol", "password": "carol-password"}
    )
    assert carol_client.get("/Authenticate/IsAdmin").json()["is_admin"] is True

    admin_client.post(
        "/Authenticate/SetUserAdmin", data={"user_id": _user_id(session, "carol")}
    )
    assert carol_client.get("/Authenticate/IsAdmin").json()["is_admin"] is False


def test_deactivated_user_is_signed_out(station_user: TestClient, session: Session):
    alice = session.get(AppUser, _user_id(session, "alice"))
    alice.is_active = False
    session.add(alice)
    session.commit()

    assert station_user.get("/QATool/GetDatasets").status_code == 401


def test_password_change_signs_out_other_sessions_only(
    admin_client: TestClient,
):
    other_device = TestClient(admin_client.app)
    other_device.post(
        "/Authenticate/SignIn", data={"username": "admin", "password": "admin"}
    )
    assert other_device.get("/Authenticate/IsAdmin").json()["is_admin"] is True

    admin_client.post(
        "/Authenticate/ChangePassword",
        data={
            "current_password": "admin",
            "new_password": "new-secret",
            "confirm_password": "new-secret",
        },
    )
    assert admin_client.get("/Authenticate/IsAdmin").json()["is_admin"] is True
    assert other_device.get("/Authenticate/IsAdmin").json()["is_admin"] is False


def test_admin_password_reset_signs_out_the_user(
    admin_client: TestClient, station_user: TestClient, session: Session
):
    admin_client.post(
        "/Authenticate/ResetPassword",
        data={
            "user_id": _user_id(session, "alice"),
            "new_password": "reset-password",
            "confirm_password": "reset-password",
        },
    )
    assert station_user.get("/QATool/GetDatasets").status_code == 401
    assert admin_client.get("/Authenticate/IsAdmin").json()["is_admin"] is True


@pytest.mark.parametrize(
    ("remember", "after", "signed_in"),
    [
        (False, timedelta(hours=11), True),
        (False, timedelta(hours=13), False),
        (True, timedelta(days=29), True),
        (True, timedelta(days=31), False),
    ],
)
def test_session_lifetime(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    remember: bool,
    after: timedelta,
    signed_in: bool,
):
    login = {"username": "admin", "password": "admin"}
    if remember:
        login["remember"] = "on"
    client.post("/Authenticate/SignIn", data=login)

    _shift_clock(monkeypatch, after)
    assert client.get("/Authenticate/IsAdmin").json()["is_admin"] is signed_in


def test_old_session_format_is_signed_out(client: TestClient):
    """Sessions from before this change carried permissions in the cookie."""
    client.post("/Authenticate/SignIn", data={"username": "admin", "password": "admin"})
    session_data = {"user": {"id": 1, "username": "admin", "roles": ["Admin"]}}
    signer = itsdangerous.TimestampSigner(str(settings.secret_key))
    cookie = signer.sign(
        base64.b64encode(json.dumps(session_data).encode("utf-8"))
    ).decode("utf-8")
    client.cookies.set("session", cookie)

    assert client.get("/Authenticate/IsAdmin").json()["is_admin"] is False


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, True), ("true", True), ("false", False), ("0", False)],
)
def test_https_only_setting(
    monkeypatch: pytest.MonkeyPatch, value: str | None, expected: bool
):
    if value is None:
        monkeypatch.delenv("QA_TOOL_HTTPS_ONLY", raising=False)
    else:
        monkeypatch.setenv("QA_TOOL_HTTPS_ONLY", value)
    assert Settings().https_only is expected
    # The cookies the server sets: __Host- names over HTTPS only
    assert Settings().cookie_name("session") == (
        "__Host-session" if expected else "session"
    )


def test_users_tab_for_admins_only(admin_client, session):
    from .helpers import _login_new_user

    page = admin_client.get("/Manage/Users")
    assert page.status_code == 200
    assert 'href="/Manage/Users"' in page.text
    assert 'href="/Manage/Users"' in admin_client.get("/Manage").text

    user = _login_new_user(admin_client, session, "bob", ["qa"])
    assert 'href="/Manage/Users"' not in user.get("/Manage").text
    denied = user.get("/Manage/Users", follow_redirects=False)
    assert denied.headers["location"] == "/Authenticate/AccessDenied"

    # The old address still works, with its message
    moved = admin_client.get("/Authenticate/Users?user_created=1", follow_redirects=False)
    assert moved.status_code == 301
    assert moved.headers["location"] == "/Manage/Users?user_created=1"
    created = admin_client.post(
        "/Authenticate/CreateUser",
        data={"username": "carl", "password": "carl-password"},
        follow_redirects=False,
    )
    assert created.headers["location"] == "/Manage/Users?user_created=1"


def test_errors_are_shown_once_and_not_taken_from_the_address(
    admin_client: TestClient, session: Session
):
    admin = session.exec(select(AppUser).where(AppUser.username == "admin")).one()
    admin_client.post(
        "/Authenticate/SetUserAdmin", data={"user_id": admin.id}, follow_redirects=False
    )

    message = "You cannot remove your own admin rights"
    assert message in admin_client.get("/Manage/Users").text
    assert message not in admin_client.get("/Manage/Users").text

    for page in ("/Manage/Users", "/Manage/Stations", "/Authenticate/Account"):
        text = admin_client.get(page, params={"error": "Call 0800 SUPPORT"}).text
        assert "0800 SUPPORT" not in text, page


def test_an_error_is_shown_only_on_its_page(admin_client: TestClient, session: Session):
    admin = session.exec(select(AppUser).where(AppUser.username == "admin")).one()
    admin_client.post(
        "/Authenticate/SetUserAdmin", data={"user_id": admin.id}, follow_redirects=False
    )

    # Its page (Manage Users) not loaded: another page drops it, without showing it
    message = "You cannot remove your own admin rights"
    assert message not in admin_client.get("/Authenticate/Account").text
    assert message not in admin_client.get("/Manage/Users").text


def test_a_long_error_is_cut(admin_client: TestClient, session: Session):
    admin = session.exec(select(AppUser).where(AppUser.username == "admin")).one()
    # The error repeats the invalid entry: as long as the session cookie allows
    # (about 4 KB), the error would be lost
    response = admin_client.post(
        "/Authenticate/UpdateUserAccess",
        data={"user_id": admin.id, "station_access": json.dumps(["x" * 10_000])},
        follow_redirects=False,
    )

    assert len(response.headers["set-cookie"]) < 2000
    page = admin_client.get("/Manage/Users").text
    assert "Invalid station rights: " in page
    assert "x" * 400 not in page


def test_footer_links_source_code(client: TestClient, monkeypatch):
    """Every page links to the source code (AGPL), at the configured address."""
    from ..config import DEFAULT_SOURCE_URL
    from ..web import templates

    assert f'href="{DEFAULT_SOURCE_URL}"' in client.get("/Help").text
    # A deployment (e.g. of a fork) sets its own address
    monkeypatch.setitem(templates.env.globals, "source_url", "https://example.org/fork")
    assert 'href="https://example.org/fork"' in client.get("/Help").text
