import pytest
from sqlmodel import Session, select

from ..auth.permissions import (
    ADMIN_ROLE,
    PERM_DELETE,
    PERM_FLAG,
    PERM_IMPORT,
    PERM_QA,
    CurrentUser,
)
from ..auth.users import create_user, load_current_user
from ..models import AppUser

ALICE = CurrentUser(
    id=2,
    username="alice",
    is_admin=False,
    station_permissions={
        "jfj": frozenset({PERM_QA, PERM_FLAG}),
        "bea": frozenset({PERM_QA}),
    },
)
ADMIN = CurrentUser(id=1, username="admin", is_admin=True, station_permissions={})


@pytest.mark.parametrize(
    ("permission", "station", "allowed"),
    [
        (PERM_FLAG, "JFJ", True),
        (PERM_FLAG, "jfj", True),
        (PERM_FLAG, "BEA", False),
        (PERM_QA, "OTHER", False),
        # No station: never, even with the right on every station
        (PERM_QA, None, False),
        (PERM_QA, "", False),
    ],
)
def test_can_on_a_station(permission: str, station: str | None, allowed: bool):
    assert ALICE.can(permission, station) is allowed


def test_can_on_any_station():
    assert ALICE.can_on_any_station(PERM_FLAG)
    assert not ALICE.can_on_any_station(PERM_DELETE)


def test_admins_can_everything_on_a_station():
    assert ADMIN.can(PERM_DELETE, "ANY")
    assert ADMIN.can_on_any_station(PERM_IMPORT)
    assert not ADMIN.can(PERM_DELETE, None)


def test_load_current_user(session: Session):
    user = create_user(
        session,
        "bob",
        "pw",
        roles=[],
        station_access=[
            {"station": "JFJ", "permissions": [PERM_QA, PERM_IMPORT]},
            {"station": "BEA", "permissions": [PERM_QA]},
        ],
    )
    bob = load_current_user(session, user)
    assert bob == CurrentUser(
        id=user.id,
        username="bob",
        is_admin=False,
        station_permissions={
            "jfj": frozenset({PERM_QA, PERM_IMPORT}),
            "bea": frozenset({PERM_QA}),
        },
    )

    admin = session.exec(select(AppUser).where(AppUser.username == "admin")).one()
    assert load_current_user(session, admin).is_admin


def test_admin_role_is_case_insensitive(session: Session):
    user = create_user(
        session, "carol", "pw", roles=[ADMIN_ROLE.upper()], station_access=[]
    )
    assert load_current_user(session, user).is_admin
