"""The default admin is created only when there is no active admin at all."""

import logging
from collections.abc import Iterator

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from ..auth.permissions import ADMIN_ROLE
from ..auth.users import (
    authenticate,
    create_user,
    ensure_auth_initialized,
    set_user_admin,
)
from ..config import settings
from ..models import AppUser, UserRole


@pytest.fixture
def empty_db() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as db:
        yield db


def _admins(db: Session) -> list[str]:
    return sorted(
        db.scalars(
            select(AppUser.username)
            .join(UserRole, UserRole.user_id == AppUser.id)
            .where(UserRole.role == ADMIN_ROLE)
        ).all()
    )


def _user(db: Session, username: str) -> AppUser:
    user = db.scalar(select(AppUser).where(AppUser.username == username))
    assert user is not None
    return user


def test_admin_is_created_with_the_configured_password(empty_db: Session):
    ensure_auth_initialized(empty_db)
    assert _admins(empty_db) == ["admin"]
    assert authenticate(empty_db, "admin", settings.default_admin_password)


def test_without_password_a_random_one_is_logged(
    empty_db: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.setattr(settings, "default_admin_password", "")
    with caplog.at_level(logging.WARNING, logger="backend.auth"):
        ensure_auth_initialized(empty_db)

    assert not authenticate(empty_db, "admin", "admin")
    (record,) = caplog.records
    _, password = record.args
    assert len(password) >= 16
    assert authenticate(empty_db, "admin", password)


def test_renamed_admin_is_not_recreated(empty_db: Session):
    ensure_auth_initialized(empty_db)
    _user(empty_db, "admin").username = "boss"
    empty_db.commit()

    ensure_auth_initialized(empty_db)
    assert _admins(empty_db) == ["boss"]
    assert empty_db.scalar(select(AppUser).where(AppUser.username == "admin")) is None


def test_other_admin_prevents_recreation(empty_db: Session):
    ensure_auth_initialized(empty_db)
    create_user(
        empty_db, "boss", "secret-password", roles=[ADMIN_ROLE], station_access=[]
    )
    admin = _user(empty_db, "admin")
    empty_db.delete(admin)
    empty_db.commit()

    ensure_auth_initialized(empty_db)
    assert _admins(empty_db) == ["boss"]


def test_admin_is_created_when_all_admins_are_inactive(empty_db: Session):
    ensure_auth_initialized(empty_db)
    admin = _user(empty_db, "admin")
    admin.username = "old-admin"
    admin.is_active = False
    empty_db.commit()

    ensure_auth_initialized(empty_db)
    assert _admins(empty_db) == ["admin", "old-admin"]


def test_existing_user_with_that_name_is_not_made_admin(
    empty_db: Session, caplog: pytest.LogCaptureFixture
):
    ensure_auth_initialized(empty_db)
    admin = _user(empty_db, "admin")
    create_user(
        empty_db, "boss", "secret-password", roles=[ADMIN_ROLE], station_access=[]
    )
    set_user_admin(empty_db, admin.id or 0, make_admin=False)
    boss = _user(empty_db, "boss")
    boss.is_active = False
    empty_db.commit()

    with caplog.at_level(logging.ERROR, logger="backend.auth"):
        ensure_auth_initialized(empty_db)

    assert _admins(empty_db) == ["boss"]
    assert "already exists" in caplog.text


def test_short_default_admin_password_is_refused_outside_development(
    empty_db: Session, monkeypatch, caplog
):
    monkeypatch.setattr(settings, "dev", False)
    monkeypatch.setattr(settings, "default_admin_password", "short")

    with caplog.at_level(logging.ERROR):
        ensure_auth_initialized(empty_db)

    assert _admins(empty_db) == []
    assert "fewer than 10 characters" in caplog.text

    monkeypatch.setattr(settings, "default_admin_password", "long-enough-1")
    ensure_auth_initialized(empty_db)
    assert _admins(empty_db) == ["admin"]
