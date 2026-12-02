from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from .auth.permissions import (
    PERM_DELETE,
    PERM_FLAG,
    PERM_IMPORT,
    PERM_QA,
    CurrentUser,
)
from .auth.sessions import get_current_user, login_redirect
from .config import settings
from .models import Dataset

templates = Jinja2Templates(directory=str(settings.templates_dir))
# The address of the source code, for the footer of every page
templates.env.globals["source_url"] = settings.source_url


def _json_response(message: str | None = None, success: bool = True) -> JSONResponse:
    return JSONResponse({"success": success, "message": message})


def _parse_dataset_id(raw: str) -> int:
    cleaned = raw.strip().replace("{", "").replace("}", "")
    try:
        return int(cleaned)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail="Invalid dataset id") from ex


def _normalize_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _template_context(request: Request, title: str, **kwargs: Any) -> dict[str, Any]:
    user = get_current_user(request)
    return {
        "request": request,
        "title": title,
        "username": user.username if user else None,
        "is_authenticated": user is not None,
        "can_qa": user is not None and user.can_on_any_station(PERM_QA),
        "can_import": user is not None and user.can_on_any_station(PERM_IMPORT),
        "can_flag": user is not None and user.can_on_any_station(PERM_FLAG),
        "can_delete": user is not None and user.can_on_any_station(PERM_DELETE),
        **kwargs,
    }


# Session key of an error to show on the page redirected to: {"page", "message"}
_ERROR_KEY = "error"
# Longer messages (e.g. repeating submitted data) are cut: the session is a
# cookie, which browsers ignore above about 4 KB
_ERROR_MAX_LENGTH = 300


def redirect_with_error(request: Request, path: str, message: str) -> RedirectResponse:
    """Redirect to the page `path`, which shows `message` once (see `pop_error`).
    The message is kept in the session, not in the address, so that a link can't
    make the site show any text."""
    if len(message) > _ERROR_MAX_LENGTH:
        message = message[: _ERROR_MAX_LENGTH - 1] + "…"
    request.session[_ERROR_KEY] = {"page": path, "message": message}
    return RedirectResponse(url=path, status_code=303)


def pop_error(request: Request) -> str | None:
    """The error set by `redirect_with_error` for this page, removed: shown once.
    One left for another page (that wasn't loaded) is dropped, not shown here."""
    error = request.session.pop(_ERROR_KEY, None)
    if isinstance(error, dict) and error.get("page") == request.url.path:
        return error.get("message")
    return None


def _current_url(request: Request) -> str:
    """Path and query of the request, to come back to after signing in."""
    query = request.url.query
    return f"{request.url.path}?{query}" if query else request.url.path


def _ensure_api_access(request: Request, permission: str | None = None) -> CurrentUser:
    user = get_current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if permission and not user.can_on_any_station(permission):
        raise HTTPException(status_code=403, detail="Access denied")
    return user


# Access control of the routes.
#
# Every route declares who may call it with one of the dependencies below, e.g.
# `user: CurrentUser = Depends(api_user(PERM_QA))`, or `dependencies=[Depends(public)]`
# for routes open to everyone. A test (test_route_access.py) fails for any route
# without one, so a new route cannot be left unprotected by mistake.
#
# These only check the right on *some* station; routes working on a dataset or
# station still check the right on that one (_ensure_dataset_access).


class PageAccessDenied(Exception):
    """Raised by the page dependencies; main.py answers with `response` (a redirect
    to the sign-in or access denied page) instead of a JSON error."""

    def __init__(self, response: Response) -> None:
        self.response = response


def _access_rule(dependency):
    dependency.is_access_rule = True
    return dependency


@_access_rule
def public() -> None:
    """Open to everyone, signed in or not."""


def api_user(permission: str | None = None):
    """The signed-in user: 401 when signed out, 403 without `permission` on any
    station."""

    def dependency(request: Request) -> CurrentUser:
        return _ensure_api_access(request, permission)

    return _access_rule(dependency)


@_access_rule
def api_admin(request: Request) -> CurrentUser:
    """The signed-in admin: 401 when signed out, 403 for other users."""
    user = _ensure_api_access(request)
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Access denied")
    return user


@_access_rule
def page_user(request: Request) -> CurrentUser:
    """The signed-in user of a page; signed out, redirects to the sign-in page
    (and back here after signing in)."""
    user = get_current_user(request)
    if user is None:
        raise PageAccessDenied(login_redirect(_current_url(request)))
    return user


@_access_rule
def page_admin(request: Request) -> CurrentUser:
    """The signed-in admin of a page; other users get the access denied page."""
    user = page_user(request)
    if not user.is_admin:
        raise PageAccessDenied(
            RedirectResponse(url="/Authenticate/AccessDenied", status_code=303)
        )
    return user


def _dataset_access_allowed(
    user: CurrentUser, dataset: Dataset, permission: str
) -> bool:
    """Whether the user holds `permission` on the station the dataset belongs to."""
    return user.can(permission, dataset.station_code)


def _ensure_dataset_access(
    user: CurrentUser,
    dataset: Dataset,
    permission: str,
    error_detail: str = "Access denied",
) -> None:
    if not _dataset_access_allowed(user, dataset, permission):
        raise HTTPException(status_code=403, detail=error_detail)


# MySQL: waited longer than innodb_lock_wait_timeout for a row lock
MYSQL_LOCK_WAIT_TIMEOUT = 1205
# MySQL: two transactions waited for each other's row locks; one was undone
MYSQL_DEADLOCK = 1213

LOCK_CONFLICT_MESSAGE = "The dataset is being changed (e.g. imported): try again in a moment"


def is_lock_conflict(ex: Exception) -> bool:
    """Whether a database error is a row lock not obtained (MySQL): a lock wait
    timeout, or a deadlock (the transaction was undone). Another request was
    changing the same rows: trying again later works (409)."""
    return isinstance(ex, OperationalError) and getattr(ex.orig, "args", ())[:1] in (
        (MYSQL_LOCK_WAIT_TIMEOUT,),
        (MYSQL_DEADLOCK,),
    )


class DatasetAction(StrEnum):
    """What a locked dataset can't be (in the message of `_ensure_unlocked`)."""

    EDITED = "edited"
    REIMPORTED = "re-imported"
    DELETED = "deleted"


def _ensure_unlocked(
    db: Session, *datasets: Dataset, action: DatasetAction = DatasetAction.EDITED
) -> None:
    """Raise 423 if any of the given datasets is locked.

    Locks their rows until the request commits (MySQL; SQLite has one writer at a
    time anyway): writes to the same dataset wait for each other, and locking a
    dataset waits for the writes in progress. Their `locked` is read again,
    as committed by others meanwhile.

    A schema change (new data columns) commits on MySQL and so releases the row
    locks: call it again after one.
    """
    try:
        db.exec(
            select(Dataset)
            .where(Dataset.id.in_(sorted(dataset.id for dataset in datasets)))
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    except OperationalError as ex:
        if not is_lock_conflict(ex):
            raise
        raise HTTPException(status_code=409, detail=LOCK_CONFLICT_MESSAGE) from ex
    locked = [dataset for dataset in datasets if dataset.locked]
    if not locked:
        return
    if len(locked) == 1:
        message = f"Dataset '{locked[0].name}' is locked and cannot be {action}"
    else:
        message = f"One or more of these datasets are locked and cannot be {action}"
    raise HTTPException(status_code=423, detail=message)
