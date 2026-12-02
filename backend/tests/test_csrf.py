import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from ..csrf import is_cross_site_request


def _request(method: str, headers: dict[str, str]) -> Request:
    return Request(
        {
            "type": "http",
            "method": method,
            "path": "/",
            "headers": [
                (name.lower().encode(), value.encode())
                for name, value in {"host": "qa.example.org", **headers}.items()
            ],
        }
    )


@pytest.mark.parametrize(
    ("method", "headers", "cross_site"),
    [
        # Reading is always allowed
        ("GET", {"sec-fetch-site": "cross-site"}, False),
        # Sec-Fetch-Site decides when present
        ("POST", {"sec-fetch-site": "same-origin"}, False),
        ("POST", {"sec-fetch-site": "none"}, False),
        ("POST", {"sec-fetch-site": "same-site"}, True),
        ("POST", {"sec-fetch-site": "cross-site"}, True),
        (
            "POST",
            {"sec-fetch-site": "cross-site", "origin": "https://qa.example.org"},
            True,
        ),
        # Otherwise Origin, else Referer, must be the app's host
        ("POST", {"origin": "https://qa.example.org"}, False),
        ("POST", {"origin": "http://qa.example.org"}, False),
        ("DELETE", {"origin": "https://evil.example"}, True),
        ("POST", {"origin": "https://sub.qa.example.org"}, True),
        ("POST", {"origin": "null"}, True),
        ("POST", {"referer": "https://qa.example.org/Manage/Users"}, False),
        ("POST", {"referer": "https://evil.example/qa.example.org"}, True),
        # No browser headers at all: not from a browser, no victim's cookie
        ("POST", {}, False),
    ],
)
def test_is_cross_site_request(method: str, headers: dict[str, str], cross_site: bool):
    assert is_cross_site_request(_request(method, headers), []) is cross_site


def test_trusted_origins():
    request = _request("POST", {"origin": "https://qa.example.org:8443"})
    assert is_cross_site_request(request, [])
    assert not is_cross_site_request(request, ["https://qa.example.org:8443"])


def test_cross_site_requests_are_rejected(admin_client: TestClient):
    response = admin_client.post(
        "/Authenticate/AddStation",
        data={"code": "EVIL"},
        headers={"Origin": "https://evil.example"},
        follow_redirects=False,
    )
    assert response.status_code == 403
    assert response.json() == {
        "success": False,
        "message": "Cross-site request rejected",
    }
    stations = admin_client.get("/Manage/Stations").text
    assert "EVIL" not in stations


def test_same_origin_requests_are_accepted(admin_client: TestClient):
    # The test client's host is "testserver"
    response = admin_client.post(
        "/Authenticate/AddStation",
        data={"code": "MINE"},
        headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/Manage/Stations?station_created=1"
