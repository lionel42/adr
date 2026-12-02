import json

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlmodel import Session, select

from ..auth.device_cookie import device_of, set_device_cookie
from ..auth.permissions import ADMIN_ROLE, PERM_QA, CurrentUser
from ..auth.sessions import (
    get_current_user,
    login_redirect,
    login_user,
    logout_user,
    refresh_login,
    safe_return_url,
)
from ..auth.users import (
    authenticate,
    change_password,
    check_new_password,
    create_user,
    MAX_PASSWORD_LENGTH,
    MAX_USERNAME_LENGTH,
    get_user,
    list_users,
    set_user_active,
    set_user_admin,
    set_user_password,
    update_user_access,
)
from ..stations import create_station, list_stations
from ..db import get_db
from ..login_throttle import (
    ServerBusy,
    login_throttle,
    password_check_slot,
    wait_text,
)
from ..models import Institution, Person, Station
from ..people import institution_label
from .pages import _manage_page
from ..web import (
    _current_url,
    _template_context,
    api_admin,
    api_user,
    page_admin,
    page_user,
    pop_error,
    public,
    redirect_with_error,
    templates,
)

router = APIRouter()


@router.get(
    "/Authenticate/SignIn",
    response_class=HTMLResponse,
    dependencies=[Depends(public)],
)
def signin_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "signin.html",
        _template_context(request, "Log in", error_message=None),
    )


@router.post("/Authenticate/SignIn", dependencies=[Depends(public)])
def signin(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    remember: str | None = Form(default=None),
    ReturnUrl: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> Response:
    def signin_error(message: str, status_code: int, **headers: str) -> Response:
        return templates.TemplateResponse(
            request,
            "signin.html",
            _template_context(request, "Log in", error_message=message),
            status_code=status_code,
            headers=headers,
        )

    invalid_credentials = "Could not sign in, invalid credentials!"
    # No user has such a name or password: refused without counting or hashing
    # (and unlimited user names would fill the sign-in limit's memory)
    if len(username.strip()) > MAX_USERNAME_LENGTH or len(password) > MAX_PASSWORD_LENGTH:
        return signin_error(invalid_credentials, 401)

    throttle_key = login_throttle.key(
        username, request.client.host if request.client else None
    )
    # A browser where this user signed in before: not slowed down by the failures
    # of others (see auth/device_cookie.py)
    device = device_of(request, username)
    try:
        # Taken first: an attempt answered "busy" is not counted
        with password_check_slot():
            # Counts as a failure until the password is found right
            retry_after = login_throttle.attempt(throttle_key, device)
            user = None if retry_after else authenticate(db, username, password)
    except ServerBusy:
        return signin_error(
            "The server is busy: try again in a few seconds.", 503, **{"Retry-After": "5"}
        )
    if retry_after:
        return signin_error(
            "Too many failed sign-in attempts. "
            f"Try again in {wait_text(retry_after)}.",
            429,
            **{"Retry-After": str(retry_after)},
        )
    if not user:
        return signin_error(invalid_credentials, 401)

    login_throttle.succeeded(throttle_key, device)
    login_user(request, user, remember == "on")
    response = RedirectResponse(url=safe_return_url(ReturnUrl), status_code=303)
    set_device_cookie(response, user.username, device)
    return response


@router.get(
    "/Authenticate/AccessDenied",
    response_class=HTMLResponse,
    dependencies=[Depends(public)],
)
def access_denied_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "access_denied.html",
        _template_context(request, "AccessDenied"),
    )


@router.post("/Authenticate/SignOut", dependencies=[Depends(public)])
def signout(request: Request, db: Session = Depends(get_db)) -> RedirectResponse:
    logout_user(request, db)
    return RedirectResponse(url="/Authenticate/SignIn", status_code=303)


@router.get("/Authenticate/IsAdmin", dependencies=[Depends(public)])
def is_admin_endpoint(request: Request) -> JSONResponse:
    user = get_current_user(request)
    return JSONResponse({"is_admin": user is not None and user.is_admin})


@router.get("/Authenticate/Users", dependencies=[Depends(public)])
def users_page_moved(request: Request) -> RedirectResponse:
    query = request.url.query
    return RedirectResponse(
        url="/Manage/Users" + (f"?{query}" if query else ""), status_code=301
    )


@router.get(
    "/Manage/Users",
    response_class=HTMLResponse,
)
def users_page(
    request: Request,
    user_created: str | None = None,
    updated: str | None = None,
    password_reset: str | None = None,
    admin_updated: str | None = None,
    active_updated: str | None = None,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(page_admin),
):
    return _manage_page(
        request,
        db,
        user,
        "manage_users.html",
        "users",
        "Users",
        users=list_users(db),
        stations=list_stations(db),
        user_created=user_created,
        updated=updated,
        password_reset=password_reset,
        admin_updated=admin_updated,
        active_updated=active_updated,
        error_message=pop_error(request),
    )


@router.post("/Authenticate/CreateUser", dependencies=[Depends(api_admin)])
def create_user_post(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    is_admin_user: str | None = Form(default=None),
    station_access: str = Form(default="[]"),
    db: Session = Depends(get_db),
) -> RedirectResponse:

    roles: list[str] = [ADMIN_ROLE] if is_admin_user == "on" else []
    try:
        check_new_password(password)
        access_payload = json.loads(station_access) if station_access else []
        if not isinstance(access_payload, list):
            access_payload = []
        if not access_payload:
            access_payload = [
                {"station": station["code"], "permissions": [PERM_QA]}
                for station in list_stations(db)
            ]
        create_user(
            db,
            username=username,
            password=password,
            roles=roles,
            station_access=access_payload,
        )
        return RedirectResponse(
            url="/Manage/Users?user_created=1", status_code=303
        )
    except ValueError as ex:
        return redirect_with_error(request, "/Manage/Users", str(ex))


@router.post("/Authenticate/AddStation", dependencies=[Depends(api_admin)])
def add_station_post(
    request: Request,
    code: str = Form(...),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        create_station(db, code=code)
        return RedirectResponse(url="/Manage/Stations?station_created=1", status_code=303)
    except ValueError as ex:
        return redirect_with_error(request, "/Manage/Stations", str(ex))


@router.post("/Authenticate/SetStationInstitution", dependencies=[Depends(api_admin)])
def set_station_institution_post(
    request: Request,
    code: str = Form(...),
    institution_id: str = Form(default=""),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    station = db.get(Station, code)
    institution = (
        db.get(Institution, int(institution_id)) if institution_id.isdecimal() else None
    )
    if station is None or (institution_id and institution is None):
        return redirect_with_error(
            request, "/Manage/Stations", "Unknown station or institution"
        )
    station.institution_id = institution.id if institution else None
    db.add(station)
    db.commit()
    return RedirectResponse(url="/Manage/Stations?updated=1", status_code=303)


@router.post("/Authenticate/UpdateUserAccess", dependencies=[Depends(api_admin)])
def update_user_access_post(
    request: Request,
    user_id: int = Form(...),
    station_access: str = Form(default="[]"),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        access_payload = json.loads(station_access) if station_access else []
        if not isinstance(access_payload, list):
            access_payload = []
        update_user_access(db, user_id=user_id, station_access=access_payload)
        return RedirectResponse(url="/Manage/Users?updated=1", status_code=303)
    except ValueError as ex:
        return redirect_with_error(request, "/Manage/Users", str(ex))


@router.post("/Authenticate/ResetPassword")
def reset_password_post(
    request: Request,
    user_id: int = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(api_admin),
) -> RedirectResponse:
    try:
        if user_id == current_user.id:
            # Else whoever uses an admin's open session could take the account
            raise ValueError(
                "Change your own password on the Account page: it needs your "
                "current password."
            )
        if new_password != confirm_password:
            raise ValueError("Passwords do not match")
        check_new_password(new_password)
        set_user_password(db, user_id=user_id, new_password=new_password)
        return RedirectResponse(
            url="/Manage/Users?password_reset=1", status_code=303
        )
    except ValueError as ex:
        return redirect_with_error(request, "/Manage/Users", str(ex))


@router.post("/Authenticate/SetUserActive")
def set_user_active_post(
    request: Request,
    user_id: int = Form(...),
    active: str = Form(...),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(api_admin),
) -> RedirectResponse:
    """Deactivate (active=false) or reactivate (active=true) a user."""
    make_active = active == "true"
    try:
        if not make_active and user_id == current_user.id:
            raise ValueError("You cannot deactivate yourself")
        set_user_active(db, user_id=user_id, active=make_active)
        return RedirectResponse(url="/Manage/Users?active_updated=1", status_code=303)
    except ValueError as ex:
        return redirect_with_error(request, "/Manage/Users", str(ex))


@router.post("/Authenticate/SetUserAdmin")
def set_user_admin_post(
    request: Request,
    user_id: int = Form(...),
    is_admin_user: str | None = Form(default=None),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(api_admin),
) -> RedirectResponse:
    make_admin = is_admin_user == "on"
    try:
        if not make_admin and user_id == current_user.id:
            raise ValueError("You cannot remove your own admin rights")
        set_user_admin(db, user_id=user_id, make_admin=make_admin)
        return RedirectResponse(
            url="/Manage/Users?admin_updated=1", status_code=303
        )
    except ValueError as ex:
        return redirect_with_error(request, "/Manage/Users", str(ex))


@router.get("/Authenticate/Account", response_class=HTMLResponse)
def account_page(
    request: Request,
    password_changed: str | None = None,
    db: Session = Depends(get_db),
    session_user: CurrentUser = Depends(page_user),
):
    account = get_user(db, session_user.id)
    if account is None:
        logout_user(request)
        return login_redirect(_current_url(request))

    person = db.exec(select(Person).where(Person.user_id == account["id"])).first()
    institution = (
        db.get(Institution, person.institution_id)
        if person and person.institution_id
        else None
    )
    return templates.TemplateResponse(
        request,
        "account.html",
        _template_context(
            request,
            "Account",
            account=account,
            person=person,
            institution=institution_label(institution),
            password_changed=password_changed,
            error_message=pop_error(request),
        ),
    )


@router.post("/Authenticate/ChangePassword")
def change_password_post(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user()),
) -> RedirectResponse:
    # Guessing the current password counts as failed sign-ins (same throttle)
    throttle_key = login_throttle.key(
        user.username, request.client.host if request.client else None
    )
    try:
        # Checked first: a mistyped new password is no guess of the current one
        if new_password != confirm_password:
            raise ValueError("New passwords do not match")
        check_new_password(new_password)
        if len(current_password) > MAX_PASSWORD_LENGTH:
            raise ValueError("Current password is incorrect")
        try:
            with password_check_slot():
                # Counts as a failure until the current password is found right
                retry_after = login_throttle.attempt(throttle_key)
                if retry_after:
                    raise ValueError(
                        f"Too many wrong passwords. Try again in {wait_text(retry_after)}."
                    )
                change_password(
                    db,
                    user_id=user.id,
                    current_password=current_password,
                    new_password=new_password,
                )
        except ServerBusy:
            raise ValueError("The server is busy: try again in a few seconds.")
        login_throttle.succeeded(throttle_key)
        # Other sessions of this user are now signed out; keep this one
        refresh_login(request, db)
        return RedirectResponse(
            url="/Authenticate/Account?password_changed=1", status_code=303
        )
    except ValueError as ex:
        return redirect_with_error(request, "/Authenticate/Account", str(ex))
