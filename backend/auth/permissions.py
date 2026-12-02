"""The admin role and the rights on stations, and the signed-in user with them."""

from collections.abc import Mapping
from dataclasses import dataclass

from ..models import StationAccess

ADMIN_ROLE = "Admin"

PERM_QA = "qa"
PERM_IMPORT = "import"
PERM_FLAG = "flag"
PERM_DELETE = "delete"

PERMISSIONS = [PERM_QA, PERM_IMPORT, PERM_FLAG, PERM_DELETE]


def normalize_items(values: list[str]) -> list[str]:
    unique: dict[str, str] = {}
    for value in values:
        item = value.strip()
        if not item:
            continue
        key = item.lower()
        if key not in unique:
            unique[key] = item
    return list(unique.values())


def normalize_permissions(values: list[str]) -> list[str]:
    cleaned = []
    for value in values:
        item = str(value).strip().lower()
        if item and item in PERMISSIONS:
            cleaned.append(item)
    return normalize_items(cleaned)


def rights_from_row(row: StationAccess) -> list[str]:
    rights: list[str] = []
    if row.can_qa:
        rights.append(PERM_QA)
    if row.can_import:
        rights.append(PERM_IMPORT)
    if row.can_flag:
        rights.append(PERM_FLAG)
    if row.can_delete:
        rights.append(PERM_DELETE)
    return rights


@dataclass(frozen=True)
class CurrentUser:
    """The signed-in user, with their rights as in the database at this request."""

    id: int
    username: str
    is_admin: bool
    # Station code (lowercase) -> the user's permissions on that station
    station_permissions: Mapping[str, frozenset[str]]

    def can(self, permission: str, station: str | None) -> bool:
        """Whether the user holds `permission` on `station` (case insensitive).
        Admins hold every permission; nobody holds one on no station."""
        if not station:
            return False
        if self.is_admin:
            return True
        return permission in self.station_permissions.get(station.lower(), ())

    def can_on_any_station(self, permission: str) -> bool:
        """Whether the user holds `permission` on at least one station (admins:
        always). Enough to see a page or call an endpoint; the station of the data
        is checked with `can`."""
        return self.is_admin or any(
            permission in permissions
            for permissions in self.station_permissions.values()
        )
