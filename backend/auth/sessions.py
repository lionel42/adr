"""Signing in and out: the session cookie and the signed-in user."""

import hmac
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from urllib.parse import urlencode

from fastapi import Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from ..config import settings
from ..models import AppUser
from .permissions import CurrentUser
from .users import load_current_user

SESSION_LIFETIME = timedelta(hours=12)
REMEMBER_ME_LIFETIME = timedelta(days=30)


def _password_fingerprint(password_hash: str) -> str:
    """Value stored in the session that changes whenever the password changes,
    so that changing a password signs out all other sessions of that user."""
    return hmac.new(
        settings.secret_key.encode("utf-8"), password_hash.encode("utf-8"), sha256
    ).hexdigest()


def login_user(request: Request, user: AppUser, remember: bool) -> None:
    # The session only identifies the user; roles and permissions are loaded
    # from the database on every request (see load_session_user)
    lifetime = REMEMBER_ME_LIFETIME if remember else SESSION_LIFETIME
    request.session.clear()
    request.session["user_id"] = user.id
    request.session["password"] = _password_fingerprint(user.password_hash)
    request.session["version"] = user.session_version or 0
    request.session["expires_at"] = (datetime.now(UTC) + lifetime).isoformat()


def refresh_login(request: Request, db: Session) -> None:
    """Keep the current session valid after the user's own password changed."""
    user = db.get(AppUser, request.session.get("user_id"))
    if user:
        request.session["password"] = _password_fingerprint(user.password_hash)


def logout_user(request: Request, db: Session | None = None) -> None:
    """Clear the session cookie. With `db`, also end the user's sessions on the
    server side: the cookie is signed but stored by the browser, so a copy of it
    would otherwise work until it expires (up to 30 days). This signs the user out
    on their other devices too."""
    user_id = request.session.get("user_id")
    request.session.clear()
    if db is None or user_id is None:
        return
    user = db.get(AppUser, user_id)
    if user is not None:
        user.session_version = (user.session_version or 0) + 1
        db.add(user)
        db.commit()


def load_session_user(request: Request, db: Session) -> CurrentUser | None:
    """Return the signed-in user with current roles and permissions, or None.

    The session is cleared if it expired, the user no longer exists or is
    inactive, the password changed since the session was created, or the user
    signed out since (session version).
    """
    user_id = request.session.get("user_id")
    if user_id is None:
        # Not signed in, or a session from before user_id was stored
        request.session.clear()
        return None

    try:
        expires_at = datetime.fromisoformat(request.session.get("expires_at", ""))
    except ValueError:
        expires_at = None
    user = db.get(AppUser, user_id)
    if (
        expires_at is None
        or datetime.now(UTC) > expires_at
        or user is None
        or not user.is_active
        # Sessions from before the version was stored count as version 0
        or request.session.get("version", 0) != (user.session_version or 0)
        or not compare_digest(
            request.session.get("password", ""),
            _password_fingerprint(user.password_hash),
        )
    ):
        request.session.clear()
        return None

    return load_current_user(db, user)


def get_current_user(request: Request) -> CurrentUser | None:
    """The user loaded for this request by load_session_user."""
    return getattr(request.state, "user", None)


def login_redirect(return_url: str = "") -> RedirectResponse:
    target = "/Authenticate/SignIn"
    if return_url:
        target = f"{target}?{urlencode({'ReturnUrl': return_url})}"
    return RedirectResponse(url=target, status_code=303)


def safe_return_url(return_url: str | None, default: str = "/Home/Index") -> str:
    """Return `return_url` only if it is a path on this site, else `default`.

    Prevents open redirects (e.g. ReturnUrl=https://evil.example after login).
    """
    if not return_url or not return_url.startswith("/") or return_url.startswith("//"):
        return default
    # Browsers treat "\" like "/" and drop tabs/newlines, so "/\evil.example" or
    # "/\t/evil.example" would also lead to another host
    if "\\" in return_url or any(ord(char) < 0x20 for char in return_url):
        return default
    return return_url
