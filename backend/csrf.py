"""Protection against cross-site request forgery (CSRF).

The session cookie is sent with every request to the app, including requests that
another site makes the browser send (e.g. a hidden form posting to
/Authenticate/SetUserAdmin). The cookie's SameSite=Lax stops this for other
sites, but not for other apps on the same site (e.g. another subdomain).

So state-changing requests (anything but GET/HEAD/OPTIONS) are only accepted when
the browser says they come from the app's own pages:

1. `Sec-Fetch-Site` (sent by all current browsers) must be `same-origin`, or
   `none` (the user typed the URL / used a bookmark).
2. Without it, `Origin` (or else `Referer`) must be the app's own host, or one of
   QA_TOOL_TRUSTED_ORIGINS.
3. Requests with none of these headers are not from a browser (scripts, tests)
   and are accepted: they cannot carry a victim's cookie.

This is why state-changing actions must never be GET requests.
"""

from urllib.parse import urlsplit

from starlette.requests import Request

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _host_of(url: str) -> str | None:
    try:
        return urlsplit(url).netloc.lower() or None
    except ValueError:
        return None


def is_cross_site_request(request: Request, trusted_origins: list[str]) -> bool:
    """Whether the request changes state and was not sent by the app's own pages."""
    if request.method in SAFE_METHODS:
        return False

    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None:
        return fetch_site.lower() not in ("same-origin", "none")

    source = request.headers.get("origin") or request.headers.get("referer")
    if source is None:
        return False
    # "null" (e.g. a sandboxed iframe) or anything else unparsable is rejected.
    # Only the host is compared: behind a proxy terminating HTTPS, the app sees
    # http:// while the browser sends https://.
    source_host = _host_of(source)
    allowed = {request.headers.get("host", "").lower()} | {
        host for host in map(_host_of, trusted_origins) if host
    }
    return source_host is None or source_host not in allowed
