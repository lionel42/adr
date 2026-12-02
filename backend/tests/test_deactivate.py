"""Deactivating users: the way to remove someone's access (every user keeps QA
rights on new stations)."""

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from ..auth.users import create_user
from ..models import AppUser
from .helpers import _login_new_user, _shown_error


def _user_id(session: Session, username: str) -> int:
    return session.exec(select(AppUser.id).where(AppUser.username == username)).one()


def _set_active(admin_client: TestClient, user_id: int, active: bool):
    return admin_client.post(
        "/Authenticate/SetUserActive",
        data={"user_id": user_id, "active": "true" if active else "false"},
        follow_redirects=False,
    )


def _sign_in(client: TestClient, username: str) -> int:
    """The status of signing in (200 after the redirect when it worked)."""
    return client.post(
        "/Authenticate/SignIn", data={"username": username, "password": "pw"}
    ).status_code


def test_deactivated_user_is_signed_out_and_cannot_sign_in(
    admin_client: TestClient, session: Session
):
    alice = _login_new_user(admin_client, session, "alice", ["qa"])
    assert alice.get("/People/GetData").status_code == 200
    # A copy of the session cookie (e.g. stolen): the browser's own is cleared
    # on the first refused request
    copied_cookies = dict(alice.cookies)

    response = _set_active(admin_client, _user_id(session, "alice"), False)

    assert response.headers["location"] == "/Manage/Users?active_updated=1"
    # The open session no longer works
    assert alice.get("/People/GetData").status_code == 401
    assert _sign_in(TestClient(admin_client.app), "alice") != 200

    # Reactivated: signs in again, with the same rights; the session open before
    # stays ended
    _set_active(admin_client, _user_id(session, "alice"), True)
    copy = TestClient(admin_client.app, cookies=copied_cookies)
    assert copy.get("/People/GetData").status_code == 401
    again = TestClient(admin_client.app)
    assert _sign_in(again, "alice") == 200
    assert again.get("/People/GetData").status_code == 200


def test_admins_cannot_deactivate_themselves(admin_client: TestClient, session: Session):
    response = _set_active(admin_client, _user_id(session, "admin"), False)

    assert "cannot deactivate yourself" in _shown_error(admin_client, response)
    assert session.exec(select(AppUser).where(AppUser.username == "admin")).one().is_active


def test_a_deactivated_admin_is_signed_out(admin_client: TestClient, session: Session):
    create_user(session, "boss", "pw", roles=["Admin"], station_access=[])
    boss = TestClient(admin_client.app)
    assert _sign_in(boss, "boss") == 200

    response = _set_active(boss, _user_id(session, "admin"), False)

    assert "active_updated" in response.headers["location"]
    assert admin_client.get("/People/GetData").status_code == 401


def test_only_admins_change_the_active_status(admin_client: TestClient, session: Session):
    alice = _login_new_user(admin_client, session, "alice", ["qa", "import", "flag", "delete"])

    response = _set_active(alice, _user_id(session, "admin"), False)

    assert response.status_code == 403


def test_users_without_rights_see_no_people_or_station_metadata(
    admin_client: TestClient, session: Session
):
    """E.g. a user whose rights were all removed: no names or emails of people."""
    create_user(session, "nobody", "pw", roles=[], station_access=[])
    nobody = TestClient(admin_client.app)
    assert _sign_in(nobody, "nobody") == 200

    assert nobody.get("/People/GetData").status_code == 403
    response = nobody.get("/Manage/StationMetadata", params={"code": "TEST"}, follow_redirects=False)
    assert response.headers["location"] == "/Authenticate/AccessDenied"
