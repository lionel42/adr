"""Request bodies are limited before the user is known (see main.LimitBodySize)."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from ..config import settings


def test_too_large_body_is_refused_signed_out(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "max_request_mb", 1)
    response = client.post(
        "/People/SavePerson",
        content=b"{" + b" " * (2 * 1024 * 1024) + b"}",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert "Request too large" in response.json()["message"]


def test_too_large_body_without_content_length_is_refused(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "max_request_mb", 1)

    def chunks():
        # Sent chunked: no Content-Length to check up front
        for _ in range(2 * 16):
            yield b"x" * (64 * 1024)

    response = client.post(
        "/Authenticate/SignIn",
        content=chunks(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 413
    assert "Request too large" in response.json()["message"]


def test_normal_requests_pass(client: TestClient):
    response = client.post(
        "/Authenticate/SignIn",
        data={"username": "admin", "password": "admin"},
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_signed_out_import_is_refused_before_its_file_is_read(client: TestClient):
    """FastAPI reads the form before the route checks the user: the file of a
    signed-out client must not be received at all (main.SignedInForImport)."""
    from ..main import app

    chunk = b"x" * (64 * 1024)
    chunks = 16
    read = []
    sent = {}

    async def receive():
        read.append(1)
        return {"type": "http.request", "body": chunk, "more_body": len(read) < chunks}

    async def send(message):
        if message["type"] == "http.response.start":
            sent["status"] = message["status"]

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": "/Import/ImportCSV",
        "raw_path": b"/Import/ImportCSV", "query_string": b"", "root_path": "",
        "headers": [
            (b"host", b"testserver"),
            (b"content-type", b"multipart/form-data; boundary=XyZ"),
            (b"content-length", str(len(chunk) * chunks).encode()),
        ],
        "client": ("203.0.113.9", 1), "server": ("testserver", 80), "app": app,
    }
    asyncio.run(app(scope, receive, send))

    assert sent["status"] == 401
    assert read == []


@pytest.mark.parametrize(
    ("session", "signed_in"),
    [
        ({}, False),
        ({"user_id": 1}, False),
        ({"user_id": 1, "expires_at": "not a date"}, False),
        ({"user_id": 1, "expires_at": "2000-01-01T00:00:00+00:00"}, False),
        ({"user_id": 1, "expires_at": "2999-01-01T00:00:00+00:00"}, True),
        ({"expires_at": "2999-01-01T00:00:00+00:00"}, False),
    ],
)
def test_session_is_signed_in(session: dict, signed_in: bool):
    from ..main import _session_is_signed_in

    assert _session_is_signed_in(session) is signed_in


def test_import_without_content_length_is_refused(client: TestClient):
    """An import must state its size: refused before anything is received."""

    def chunks():
        # Sent chunked: no Content-Length
        yield b"x" * 1024

    response = client.post(
        "/Import/ImportCSV",
        content=chunks(),
        headers={"Content-Type": "multipart/form-data; boundary=XyZ"},
    )
    assert response.status_code == 411
    assert response.json()["message"] == "Upload size unknown"


def test_too_large_import_is_refused_from_its_content_length(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    response = client.post(
        "/Import/ImportCSV",
        content=b"x" * (2 * 1024 * 1024),
        headers={"Content-Type": "multipart/form-data; boundary=XyZ"},
    )
    assert response.status_code == 413
    assert "File too large (maximum 1 MB)" in response.json()["message"]
