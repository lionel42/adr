"""Signing out ends the session on the server side too: the session is a signed
cookie kept by the browser, and a copy of it used to work until it expired."""

from fastapi.testclient import TestClient
from sqlmodel import Session

from .helpers import _login_new_user


def _sign_out(client: TestClient) -> None:
    response = client.post("/Authenticate/SignOut", follow_redirects=False)
    assert response.status_code == 303


def test_a_copied_session_cookie_stops_working_after_sign_out(
    admin_client: TestClient, session: Session
):
    alice = _login_new_user(admin_client, session, "alice", ["qa"])
    stolen = TestClient(admin_client.app, cookies=dict(alice.cookies))
    assert stolen.get("/People/GetData").status_code == 200

    _sign_out(alice)

    assert stolen.get("/People/GetData").status_code == 401


def test_sign_out_ends_the_other_sessions_of_the_user_only(
    admin_client: TestClient, session: Session
):
    first = _login_new_user(admin_client, session, "alice", ["qa"])
    second = TestClient(admin_client.app)
    assert second.post(
        "/Authenticate/SignIn", data={"username": "alice", "password": "pw"}
    ).status_code == 200

    _sign_out(first)

    assert second.get("/People/GetData").status_code == 401
    # Other users stay signed in
    assert admin_client.get("/People/GetData").status_code == 200
    # Signing in again works
    assert second.post(
        "/Authenticate/SignIn", data={"username": "alice", "password": "pw"}
    ).status_code == 200
    assert second.get("/People/GetData").status_code == 200
