import base64
import logging
from hashlib import pbkdf2_hmac

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from ..auth import passwords
from ..auth.passwords import PasswordHash, hash_password, verify_password
from ..auth.users import authenticate
from ..models import AppUser


def _legacy_hash(password: str) -> str:
    """A hash as stored before the iteration count was (210,000 iterations)."""
    salt = b"0123456789abcdef"
    digest = pbkdf2_hmac("sha256", password.encode(), salt, 210_000)
    encoded = [base64.b64encode(value).decode() for value in (salt, digest)]
    return "$".join(["pbkdf2_sha256", *encoded])


def test_default_iterations():
    # The tests lower ITERATIONS (conftest.py); this is the value used in production
    assert passwords.UNKNOWN_USER_HASH.iterations == 600_000


def test_hash_stores_the_iterations():
    stored = hash_password("secret")
    prefix, iterations, _salt, _digest = stored.split("$")
    assert (prefix, int(iterations)) == ("pbkdf2_sha256", passwords.ITERATIONS)
    assert verify_password("secret", stored)
    assert not verify_password("wrong", stored)
    parsed = PasswordHash.parse(stored)
    assert parsed is not None and not parsed.needs_rehash
    assert str(parsed) == stored


def test_legacy_hashes_are_accepted_and_need_rehash():
    stored = _legacy_hash("secret")
    assert verify_password("secret", stored)
    assert not verify_password("wrong", stored)
    parsed = PasswordHash.parse(stored)
    assert parsed is not None and parsed.legacy and parsed.needs_rehash
    assert parsed.iterations == 210_000


def test_lower_iterations_need_rehash(monkeypatch: pytest.MonkeyPatch):
    stored = hash_password("secret")
    monkeypatch.setattr(passwords, "ITERATIONS", passwords.ITERATIONS * 2)
    assert verify_password("secret", stored)
    assert PasswordHash.parse(stored).needs_rehash


@pytest.mark.parametrize(
    "stored",
    [
        "secret",  # plain text written into the database
        "",
        "pbkdf2_sha256$",
        "md5$abc$def",
        "pbkdf2_sha256$abc$!!!$###",
        "pbkdf2_sha256$-5$c2FsdA==$c2FsdA==",
        "pbkdf2_sha256$99999999999$c2FsdA==$c2FsdA==",  # would stall the sign-in
        "pbkdf2_sha256$1000$c2FsdA==$c2FsdA==$extra",
    ],
)
def test_invalid_hashes_never_match(stored: str):
    assert PasswordHash.parse(stored) is None
    assert not verify_password("secret", stored)


def _admin(session: Session) -> AppUser:
    return session.exec(select(AppUser).where(AppUser.username == "admin")).one()


def test_sign_in_upgrades_legacy_hash(session: Session):
    admin = _admin(session)
    admin.password_hash = _legacy_hash("admin")
    session.commit()

    assert authenticate(session, "admin", "wrong") is None
    assert _admin(session).password_hash == _legacy_hash("admin")

    assert authenticate(session, "admin", "admin") is not None
    upgraded = _admin(session).password_hash
    assert upgraded.split("$")[1] == str(passwords.ITERATIONS)
    assert authenticate(session, "admin", "admin") is not None
    assert _admin(session).password_hash == upgraded


def test_session_of_the_upgrading_sign_in_works(session: Session, client: TestClient):
    """The session stores a fingerprint of the password hash: the sign-in that
    replaces the hash must store the new one."""
    admin = _admin(session)
    admin.password_hash = _legacy_hash("admin")
    session.commit()

    response = client.post(
        "/Authenticate/SignIn",
        data={"username": "admin", "password": "admin"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert not PasswordHash.parse(_admin(session).password_hash).needs_rehash
    assert client.get("/Manage/Users", follow_redirects=False).status_code == 200


def test_unknown_hash_format_is_logged(
    session: Session, caplog: pytest.LogCaptureFixture
):
    admin = _admin(session)
    admin.password_hash = "plain-text-secret"
    session.commit()

    with caplog.at_level(logging.WARNING, logger="backend.auth"):
        assert authenticate(session, "admin", "plain-text-secret") is None

    assert "'admin'" in caplog.text
    assert "not a known hash format" in caplog.text
    assert "plain-text-secret" not in caplog.text


def test_valid_hash_is_not_logged(session: Session, caplog: pytest.LogCaptureFixture):
    with caplog.at_level(logging.WARNING, logger="backend.auth"):
        assert authenticate(session, "admin", "wrong") is None
        assert authenticate(session, "nobody", "wrong") is None
    assert caplog.text == ""
