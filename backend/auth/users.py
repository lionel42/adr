"""User accounts: the default admin, creating users, passwords, admin status and
rights on stations."""

import logging
import secrets
import unicodedata
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete
from sqlmodel import Session, select

from ..config import settings
from ..models import (
    STATION_CODE_MAX_LEN,
    AppUser,
    Station,
    StationAccess,
    UserRole,
)
from ..stations import find_station
from .passwords import (
    UNKNOWN_USER_HASH,
    PasswordHash,
    hash_password,
    verify_password,
)
from .permissions import (
    ADMIN_ROLE,
    PERM_DELETE,
    PERM_FLAG,
    PERM_IMPORT,
    PERM_QA,
    CurrentUser,
    normalize_items,
    normalize_permissions,
    rights_from_row,
)

logger = logging.getLogger(__name__)


def _roles(db: Session, user: AppUser) -> list[str]:
    roles = db.scalars(select(UserRole.role).where(UserRole.user_id == user.id)).all()
    return sorted(normalize_items(list(roles)))


def _station_access_rows(db: Session, user: AppUser) -> list[StationAccess]:
    return list(
        db.scalars(select(StationAccess).where(StationAccess.user_id == user.id)).all()
    )


def load_current_user(db: Session, user: AppUser) -> CurrentUser:
    """The user with their current admin status and rights on stations.

    Rights are per station code without case (see `CurrentUser.can`): the rights
    on stations whose codes differ only by case (e.g. "JFJ" and "jfj", see
    `stations_differing_only_by_case`) are combined."""
    station_permissions: dict[str, frozenset[str]] = {}
    for row in _station_access_rows(db, user):
        code = row.station_code.lower()
        station_permissions[code] = station_permissions.get(code, frozenset()) | frozenset(
            rights_from_row(row)
        )
    return CurrentUser(
        id=user.id or 0,
        username=user.username,
        is_admin=any(role.lower() == ADMIN_ROLE.lower() for role in _roles(db, user)),
        station_permissions=station_permissions,
    )


def ensure_auth_initialized(db: Session) -> None:
    """Create the default admin if there is no active admin at all.

    Uses QA_TOOL_DEFAULT_ADMIN_USERNAME / QA_TOOL_DEFAULT_ADMIN_PASSWORD; without
    a password, a random one is generated and logged once.
    """
    active_admin = db.scalar(
        select(UserRole.id)
        .join(AppUser, AppUser.id == UserRole.user_id)
        .where(UserRole.role == ADMIN_ROLE, AppUser.is_active)
        .limit(1)
    )
    if active_admin is not None:
        return

    username = normalize_username(settings.default_admin_username)
    if db.scalar(select(AppUser.id).where(AppUser.username == username)) is not None:
        # Never give admin rights to an existing account just because of its name
        logger.error(
            "There is no active admin, and the user %r already exists: no admin "
            "created. Set QA_TOOL_DEFAULT_ADMIN_USERNAME to an unused name and "
            "restart.",
            username,
        )
        return

    password = settings.default_admin_password
    generated = not password
    if generated:
        password = secrets.token_urlsafe(12)
    elif len(password) < MIN_PASSWORD_LENGTH and not settings.dev:
        logger.error(
            "QA_TOOL_DEFAULT_ADMIN_PASSWORD has fewer than %d characters: no admin "
            "created. Set a longer one (or none, for a generated one) and restart.",
            MIN_PASSWORD_LENGTH,
        )
        return

    admin_user = AppUser(
        username=username,
        password_hash=hash_password(password),
        is_active=True,
        created_at=datetime.now(UTC),
    )
    db.add(admin_user)
    db.flush()
    db.add(UserRole(user_id=admin_user.id or 0, role=ADMIN_ROLE))
    db.commit()

    if generated:
        logger.warning(
            "No active admin: created the admin %r with the password %r. "
            "Sign in and change it on the Account page.",
            username,
            password,
        )
    else:
        logger.warning("No active admin: created the admin %r.", username)


def normalize_username(username: str) -> str:
    """User names are stored in lowercase: "Bob" signs in as "bob", and the
    sign-in limit (`LoginThrottle.key`) counts them the same way. Also in Unicode
    NFC form, so that an accented name typed in decomposed form ("e" + accent)
    is the same name."""
    return unicodedata.normalize("NFC", username.strip().lower())


# For the passwords set on the pages (the forms also have minlength="10"); the
# existing passwords keep working
MIN_PASSWORD_LENGTH = 10
# Longer passwords are refused without being hashed (at sign-in too). Hashing
# reduces a long password to a fixed-size key first: a long one costs no more to
# check, the limit only stops huge ones. (Pass phrases can exceed 64 characters.)
MAX_PASSWORD_LENGTH = 1024
# Longer user names are refused (at sign-in too, without being hashed). The
# database column allows more.
MAX_USERNAME_LENGTH = 64


def check_new_password(password: str) -> None:
    """Raise ValueError if `password` is too short or too long to be set."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"The password must have at least {MIN_PASSWORD_LENGTH} characters"
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(
            f"The password must have at most {MAX_PASSWORD_LENGTH} characters"
        )


def create_user(
    db: Session,
    username: str,
    password: str,
    roles: list[str],
    station_access: list[dict[str, Any]],
) -> AppUser:
    clean_username = normalize_username(username)
    if not clean_username:
        raise ValueError("Username is required")
    if len(clean_username) > MAX_USERNAME_LENGTH:
        raise ValueError(
            f"The username must have at most {MAX_USERNAME_LENGTH} characters"
        )
    if not password:
        raise ValueError("Password is required")

    existing = db.scalar(select(AppUser).where(AppUser.username == clean_username))
    if existing:
        raise ValueError("User already exists")

    user = AppUser(
        username=clean_username,
        password_hash=hash_password(password),
        is_active=True,
        created_at=datetime.now(UTC),
    )
    db.add(user)
    db.flush()

    for role in normalize_items(roles):
        db.add(UserRole(user_id=user.id or 0, role=role))

    _add_station_access(db, user.id or 0, station_access, keep_without_rights=True)

    db.commit()
    db.refresh(user)
    return user


def _to_user_dict(db: Session, user: AppUser) -> dict[str, Any]:
    access_rows = _station_access_rows(db, user)
    return {
        "id": user.id or 0,
        "username": user.username,
        "roles": _roles(db, user),
        "stations": sorted(normalize_items([row.station_code for row in access_rows])),
        "station_access": [
            {"station": row.station_code, "permissions": rights_from_row(row)}
            for row in access_rows
        ],
        "is_active": user.is_active,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def list_users(db: Session) -> list[dict[str, Any]]:
    users = db.scalars(select(AppUser).order_by(AppUser.username)).all()
    return [_to_user_dict(db, user) for user in users]


def get_user(db: Session, user_id: int) -> dict[str, Any] | None:
    user = db.scalar(select(AppUser).where(AppUser.id == user_id))
    if not user:
        return None
    return _to_user_dict(db, user)


def set_user_password(db: Session, user_id: int, new_password: str) -> None:
    if not new_password:
        raise ValueError("New password is required")
    user = db.scalar(select(AppUser).where(AppUser.id == user_id))
    if not user:
        raise ValueError("User not found")
    user.password_hash = hash_password(new_password)
    db.add(user)
    db.commit()


def set_user_admin(db: Session, user_id: int, make_admin: bool) -> None:
    user = db.scalar(select(AppUser).where(AppUser.id == user_id))
    if not user:
        raise ValueError("User not found")

    admin_role = db.scalar(
        select(UserRole).where(UserRole.user_id == user_id, UserRole.role == ADMIN_ROLE)
    )
    if make_admin:
        if not admin_role:
            db.add(UserRole(user_id=user_id, role=ADMIN_ROLE))
            db.commit()
        return

    if not admin_role:
        return
    # The caller (an active admin) can't remove its own admin rights, so an active
    # admin always remains (as for set_user_active). Should two admins remove each
    # other's at the same moment, ensure_auth_initialized creates one at startup.
    db.delete(admin_role)
    db.commit()


def set_user_active(db: Session, user_id: int, active: bool) -> None:
    """Deactivate a user (they can't sign in, their sessions end for good, see
    `load_session_user`; their rights stay for a reactivation) or reactivate
    them. The caller (an active admin) can't deactivate themselves, so an active
    admin always remains."""
    user = db.scalar(select(AppUser).where(AppUser.id == user_id))
    if not user:
        raise ValueError("User not found")
    if user.is_active and not active:
        # Ends the sessions for good: without it, a copy of an old cookie
        # (valid up to 30 days) would work again after a reactivation
        user.session_version = (user.session_version or 0) + 1
    user.is_active = active
    db.add(user)
    db.commit()


class WrongPasswordError(ValueError):
    """The current password given to change it is wrong."""


def change_password(
    db: Session, user_id: int, current_password: str, new_password: str
) -> None:
    user = db.scalar(select(AppUser).where(AppUser.id == user_id))
    if not user:
        raise ValueError("User not found")
    if not verify_password(current_password, user.password_hash):
        raise WrongPasswordError("Current password is incorrect")
    set_user_password(db, user_id, new_password)


def update_user_access(
    db: Session, user_id: int, station_access: list[dict[str, Any]]
) -> None:
    user = db.scalar(select(AppUser).where(AppUser.id == user_id))
    if not user:
        raise ValueError("User not found")

    db.exec(delete(StationAccess).where(StationAccess.user_id == user_id))

    _add_station_access(db, user_id, station_access, keep_without_rights=False)

    db.commit()


def _add_station_access(
    db: Session,
    user_id: int,
    station_access: list[dict[str, Any]],
    keep_without_rights: bool,
) -> None:
    """Add the user's rows of rights on stations from the admin form's entries
    (`{"station": code, "permissions": [...]}`). Does not commit.

    A code is matched to an existing station whatever its case (`find_station`),
    so "jfj" gives rights on "JFJ"; entries for the same station are combined. An
    unknown station is created (without rights for the other users). Entries
    without rights are skipped unless `keep_without_rights`. Raises ValueError for
    an invalid entry.
    """
    rights_by_station: dict[str, set[str]] = {}
    for entry in station_access:
        if not isinstance(entry, dict):
            raise ValueError(f"Invalid station rights: {entry!r}")
        station_code = str(entry.get("station", "")).strip()
        if not station_code:
            continue
        if len(station_code) > STATION_CODE_MAX_LEN:
            raise ValueError(
                f"Station code '{station_code}' is too long "
                f"(at most {STATION_CODE_MAX_LEN} characters)"
            )
        station = find_station(db, station_code)
        if not station:
            station = Station(
                code=station_code, display_name=station_code, is_active=True
            )
            db.add(station)
            db.flush()

        permissions = entry.get("permissions", [])
        if isinstance(permissions, str):
            permissions = [permissions]
        rights_by_station.setdefault(station.code, set()).update(
            normalize_permissions(permissions)
        )

    for station_code, rights in rights_by_station.items():
        if not rights and not keep_without_rights:
            continue
        db.add(
            StationAccess(
                user_id=user_id,
                station_code=station_code,
                can_qa=PERM_QA in rights,
                can_import=PERM_IMPORT in rights,
                can_flag=PERM_FLAG in rights,
                can_delete=PERM_DELETE in rights,
            )
        )


def authenticate(db: Session, username: str, password: str) -> AppUser | None:
    """The active user with this user name and password, else None.

    A password hash with fewer iterations than now required is replaced. This
    signs out the user's other sessions once (like a password change).
    """
    clean_username = normalize_username(username)
    user = db.scalar(select(AppUser).where(AppUser.username == clean_username))
    # The database compares with its collation: on MySQL that ignores accents too
    # ("ádmin" finds "admin"). Accept only the exact name, the one the sign-in limit
    # counts (`LoginThrottle.key`): otherwise each spelling would get its own count
    # of failures.
    if user and user.username != clean_username:
        user = None
    stored = PasswordHash.parse(user.password_hash) if user else None
    if user and stored is None:
        logger.warning(
            "The stored password of user %r is not a known hash format: this user "
            "cannot sign in until an admin resets the password.",
            user.username,
        )
    # Always one hash computation, whether the user exists or not
    password_ok = (stored or UNKNOWN_USER_HASH).verify(password)
    if not user or not user.is_active or stored is None or not password_ok:
        return None
    if stored.needs_rehash:
        user.password_hash = hash_password(password)
        db.add(user)
        db.commit()
    return user
