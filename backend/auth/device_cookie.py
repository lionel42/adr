"""Device cookie: proof that a browser signed in to an account before.

Someone failing on purpose with another user's name can slow down the sign-in of
that user name (the limit per user name of `login_throttle`) for as long as they
keep failing. The sign-in can't tell them from the real user, except for this
cookie: set at each successful sign-in, it lets that browser skip the limits per
user name and per address (see `LoginThrottle.attempt`). The browser still has its
own limit, like the one per user name and address: someone who stole the cookie
can't guess the password faster with it.

The cookie holds the user name and a random id of the device, signed with the
secret key: it can't be made for another user name. It only lifts the limits: the
password is still needed.
(OWASP: "Slow Down Online Guessing Attacks with Device Cookies".)
"""

import secrets
from datetime import timedelta

from fastapi import Request, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer

from ..config import settings
from .users import normalize_username

DEVICE_COOKIE_LIFETIME = timedelta(days=180)
DEVICE_COOKIE = settings.cookie_name("device")

_serializer = URLSafeTimedSerializer(settings.secret_key, salt="qa-tool-device-cookie")


def device_of(request: Request, username: str) -> str | None:
    """The id of the browser if its device cookie is valid for this user name."""
    token = request.cookies.get(DEVICE_COOKIE)
    if not token:
        return None
    try:
        data = _serializer.loads(
            token, max_age=int(DEVICE_COOKIE_LIFETIME.total_seconds())
        )
    except BadSignature:
        return None
    if not isinstance(data, dict) or data.get("user") != normalize_username(username):
        return None
    device = data.get("device")
    return device if isinstance(device, str) and device else None


def set_device_cookie(response: Response, username: str, device: str | None) -> None:
    """Set (or renew, keeping its id) the device cookie after a successful sign-in.
    One user name per browser: the last one signed in."""
    token = _serializer.dumps(
        {
            "user": normalize_username(username),
            "device": device or secrets.token_urlsafe(16),
        }
    )
    response.set_cookie(
        DEVICE_COOKIE,
        token,
        max_age=int(DEVICE_COOKIE_LIFETIME.total_seconds()),
        path="/",
        secure=settings.https_only,
        httponly=True,
        samesite="lax",
    )
