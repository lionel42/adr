import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DataError, IntegrityError, OperationalError
from sqlmodel import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from .auth.sessions import REMEMBER_ME_LIFETIME, load_session_user
from .auth.users import ensure_auth_initialized
from .quickstart import ensure_quickstart_defaults
from .config import settings
from .csrf import is_cross_site_request
from .dataset_storage import (
    move_qa_metadata,
    move_station_metadata,
    upgrade_dataset_tables,
)
from .nas_metadata import STATION_KEYS
from .db import engine, get_db, init_db
from .routers import auth, export, imports, manage, pages, people, qatool
from .stations import stations_differing_only_by_case
from .web import LOCK_CONFLICT_MESSAGE, PageAccessDenied, is_lock_conflict, public

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    upgrade_dataset_tables(engine)
    move_station_metadata(engine, STATION_KEYS)
    move_qa_metadata(engine)
    with Session(engine) as db:
        ensure_auth_initialized(db)
        ensure_quickstart_defaults(db)
        for codes in stations_differing_only_by_case(db):
            logger.warning(
                "Stations %s differ only by case: users' rights on them are "
                "combined. Merge them (datasets, rights) into one station.",
                ", ".join(codes),
            )
    yield


def _load_current_user(request: Request, db: Session = Depends(get_db)) -> None:
    """Runs for every route: loads the signed-in user with their current
    permissions from the database, so changes apply on the next request."""
    request.state.user = load_session_user(request, db)


app = FastAPI(
    title="Empa QA Tool - FastAPI",
    lifespan=lifespan,
    dependencies=[Depends(_load_current_user)],
    # No public API documentation
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


class SignedInForImport:
    """Refuse an import (POST /Import/...) of a signed-out client before its file
    is received: FastAPI reads (and stores) the form before the route checks the
    user, so up to QA_TOOL_MAX_UPLOAD_MB per request would be accepted from
    anyone. Only the signed session is checked here (a user, not expired): the
    route still checks the user and the import right.

    Added before SessionMiddleware, so it runs after it (with the session)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] == "POST"
            and scope["path"].startswith("/Import/")
            and not _session_is_signed_in(scope.get("session") or {})
        ):
            response = JSONResponse(
                {"success": False, "message": "Not authenticated"}, status_code=401
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _session_is_signed_in(session: dict) -> bool:
    """Whether the session has a user and has not expired (see load_session_user)."""
    try:
        expires_at = datetime.fromisoformat(session.get("expires_at", ""))
    except (TypeError, ValueError):
        return False
    return session.get("user_id") is not None and datetime.now(UTC) <= expires_at


app.add_middleware(SignedInForImport)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    # Upper bound; the actual expiry is checked in load_session_user
    max_age=int(REMEMBER_ME_LIFETIME.total_seconds()),
    https_only=settings.https_only,
    session_cookie=settings.cookie_name("session"),
)


# Skip tiny responses where compression overhead outweighs the savings
app.add_middleware(GZipMiddleware, minimum_size=500)


for mount in ["css", "js", "lib", "images"]:
    app.mount(f"/{mount}", StaticFiles(directory=settings.wwwroot / mount), name=mount)


@app.get("/favicon.ico", include_in_schema=False, dependencies=[Depends(public)])
def favicon() -> FileResponse:
    favicon_path = settings.wwwroot / "images" / "favicon.ico"
    if not favicon_path.exists():
        raise HTTPException(status_code=404, detail="favicon.ico not found")
    return FileResponse(favicon_path)


@app.middleware("http")
async def reject_cross_site_requests(request: Request, call_next):
    """CSRF protection: see csrf.py."""
    if is_cross_site_request(request, settings.trusted_origins):
        logger.warning(
            "Rejected cross-site %s %s (Origin %s, Referer %s, Sec-Fetch-Site %s)",
            request.method,
            request.url.path,
            request.headers.get("origin"),
            request.headers.get("referer"),
            request.headers.get("sec-fetch-site"),
        )
        return JSONResponse(
            {"success": False, "message": "Cross-site request rejected"},
            status_code=403,
        )
    return await call_next(request)


class LimitBodySize:
    """Stop reading a request body at its size limit, even without (or with a
    wrong) Content-Length: imports (`/Import/...`) at QA_TOOL_MAX_UPLOAD_MB, other
    requests at QA_TOOL_MAX_REQUEST_MB. The body is read before the user is
    known, so without this a signed-out client could make the server hold a huge
    body in memory or on disk. An import must state its size (Content-Length):
    refused (411) before anything is received otherwise."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return

        if scope["path"].startswith("/Import/"):
            max_mb = settings.max_upload_mb
            too_large = f"File too large (maximum {max_mb} MB)"
        else:
            max_mb = settings.max_request_mb
            too_large = f"Request too large (maximum {max_mb} MB)"
        max_bytes = max_mb * 1024 * 1024

        response = JSONResponse({"success": False, "message": too_large}, status_code=413)
        length = dict(scope["headers"]).get(b"content-length", b"")
        if scope["path"].startswith("/Import/") and not length.isdigit():
            await JSONResponse(
                {"success": False, "message": "Upload size unknown"}, status_code=411
            )(scope, receive, send)
            return
        if length.isdigit() and int(length) > max_bytes:
            await response(scope, receive, send)
            return

        received = 0
        too_large_seen = False
        response_started = False

        async def limited_receive():
            nonlocal received, too_large_seen
            if too_large_seen:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > max_bytes:
                    # Stop reading as if the client had gone: the app answers
                    # with some error, replaced by the 413 below. (An exception
                    # raised here would reach the app wrapped in an ExceptionGroup
                    # by the @app.middleware functions, and become a 400.)
                    too_large_seen = True
                    return {"type": "http.disconnect"}
            return message

        async def checked_send(message):
            nonlocal response_started
            if too_large_seen and not response_started:
                return
            response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, checked_send)
        except Exception:
            if not too_large_seen or response_started:
                raise
        if too_large_seen and not response_started:
            await response(scope, receive, send)


class SecurityHeaders:
    """Headers telling the browser what the pages may do, on every response
    (unless already set):

    - not shown in a frame of another site (clickjacking: a hidden QA tool page
      under a fake button);
    - the declared content types are used as they are (no guessing that a file
      is a script);
    - other sites only get the origin as referrer, not the full address;
    - with QA_TOOL_HTTPS_ONLY, only reached over HTTPS for a year (HSTS).

    No Content-Security-Policy for scripts: the pages use inline handlers.
    """

    HEADERS = [
        (b"content-security-policy", b"frame-ancestors 'none'"),
        (b"x-frame-options", b"DENY"),
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
    ]

    def __init__(self, app) -> None:
        self.app = app
        self.headers = list(self.HEADERS)
        if settings.https_only:
            self.headers.append((b"strict-transport-security", b"max-age=31536000"))

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                headers += [header for header in self.headers if header[0] not in present]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(SecurityHeaders)
# Added last: the outermost, so it applies before any other middleware reads
app.add_middleware(LimitBodySize)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Errors have the same body as other responses: {success: false, message}."""
    return JSONResponse(
        {"success": False, "message": exc.detail},
        status_code=exc.status_code,
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(IntegrityError)
async def integrity_error(request: Request, exc: IntegrityError) -> JSONResponse:
    """A unique index refused a row another request just added (e.g. the same flag
    set twice at the same moment). The request's changes are not committed."""
    logger.warning("Refused by a unique index: %s", exc.orig)
    return JSONResponse(
        {
            "success": False,
            "message": "Someone changed the same data at the same moment: "
            "reload and try again.",
        },
        status_code=409,
    )


@app.exception_handler(DataError)
async def data_error(request: Request, exc: DataError) -> JSONResponse:
    """A value the database refused, e.g. longer than its column (MySQL strict
    mode), where no check refused it before: the request's input, not a fault of
    the server. Answered without the database's message (it holds SQL)."""
    logger.warning("Value refused by the database: %s", exc.orig)
    return JSONResponse(
        {
            "success": False,
            "message": "A value is too long or out of range: shorten it and try again.",
        },
        status_code=400,
    )


@app.exception_handler(OperationalError)
async def operational_error(request: Request, exc: OperationalError) -> JSONResponse:
    """A row lock not obtained (MySQL lock wait timeout, or a deadlock: the
    request's transaction was undone) is answered 409, to try again; other
    database errors stay errors of the server."""
    if not is_lock_conflict(exc):
        raise exc
    logger.warning("Row lock not obtained: %s", exc.orig)
    return JSONResponse(
        {"success": False, "message": LOCK_CONFLICT_MESSAGE}, status_code=409
    )


@app.exception_handler(PageAccessDenied)
async def page_access_denied(request: Request, exc: PageAccessDenied):
    """Pages redirect to the sign-in (or access denied) page instead of an error."""
    return exc.response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    message = "; ".join(
        f"{'.'.join(str(part) for part in error['loc'][1:])}: {error['msg']}"
        for error in exc.errors()
    )
    return JSONResponse(
        {"success": False, "message": f"Invalid request: {message}"}, status_code=422
    )


@app.get("/health", dependencies=[Depends(public)])
def health() -> JSONResponse:
    return JSONResponse({"status": "ok"})


app.include_router(auth.router)
app.include_router(pages.router)
app.include_router(qatool.router)
app.include_router(imports.router)
app.include_router(manage.router)
app.include_router(export.router)
app.include_router(people.router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
