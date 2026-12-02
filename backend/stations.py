"""Stations, and the default rights of users on new stations."""

from typing import Any

from sqlalchemy import delete, func
from sqlmodel import Session, select

from .models import STATION_CODE_MAX_LEN, AppUser, Station, StationAccess


def list_stations(db: Session) -> list[dict[str, Any]]:
    rows = db.scalars(select(Station).order_by(Station.code)).all()
    return [
        {
            "code": row.code,
            "display_name": row.display_name,
            "is_active": row.is_active,
            "institution_id": row.institution_id,
        }
        for row in rows
    ]


def create_station(db: Session, code: str) -> Station:
    """Create a station (admin action), or reset and reactivate an existing one."""
    station, created = get_or_create_station(db, code)
    if not created:
        station.display_name = station.code
        station.is_active = True
    db.commit()
    db.refresh(station)
    return station


def find_station(db: Session, code: str) -> Station | None:
    """The station with this code, whatever its case: rights are checked without
    case (`CurrentUser.can`), so "jfj" must find the station "JFJ" rather than
    create another one. An exact match wins (stations created before differing
    only by case, see `stations_differing_only_by_case`)."""
    clean_code = code.strip()
    if not clean_code:
        return None
    exact = db.get(Station, clean_code)
    if exact:
        return exact
    return db.scalars(
        select(Station)
        .where(func.lower(Station.code) == clean_code.lower())
        .order_by(Station.code)
    ).first()


def stations_differing_only_by_case(db: Session) -> list[list[str]]:
    """Groups of station codes that differ only by case (e.g. ["JFJ", "jfj"]).
    They share the rights of their users; merge them by hand."""
    groups: dict[str, list[str]] = {}
    for code in db.scalars(select(Station.code).order_by(Station.code)):
        groups.setdefault(code.lower(), []).append(code)
    return [codes for codes in groups.values() if len(codes) > 1]


def get_or_create_station(db: Session, code: str) -> tuple[Station, bool]:
    """Return the station with this code (whatever its case, see `find_station`),
    creating it if needed (used by imports). Use the returned station's code.

    An existing station is left as it is. A new station gets QA rights for every
    user. Does not commit. Returns `(station, created)`.
    """
    clean_code = code.strip()
    if not clean_code:
        raise ValueError("Station code is required")
    if len(clean_code) > STATION_CODE_MAX_LEN:
        raise ValueError(
            f"Station code '{clean_code}' is too long "
            f"(at most {STATION_CODE_MAX_LEN} characters)"
        )
    existing = find_station(db, clean_code)
    if existing:
        return existing, False
    station = Station(code=clean_code, display_name=clean_code, is_active=True)
    db.add(station)
    db.flush()

    user_ids = db.scalars(select(AppUser.id)).all()
    for user_id in user_ids:
        db.add(
            StationAccess(
                user_id=user_id,
                station_code=station.code,
                can_qa=True,
                can_import=False,
                can_flag=False,
                can_delete=False,
            )
        )
    db.flush()
    return station, True


def delete_station(db: Session, code: str) -> None:
    """Delete a station and the rights on it. Does not commit."""
    db.exec(delete(StationAccess).where(StationAccess.station_code == code))
    db.exec(delete(Station).where(Station.code == code))
