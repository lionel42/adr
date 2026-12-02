"""Persons and institutions named in datasets (EBAS originator, submitter, organization).

Rights:
- a person is edited by its own user, by its creator as long as no user is linked
  to it, by the admins of its institution and by app admins;
- an institution is edited by its admins (the user who created it, and the users
  they add) and by app admins.
"""

from typing import Any

from nilutility.datatypes import DataObject
from sqlalchemy import func
from sqlmodel import Session, delete, select

from .auth.permissions import ADMIN_ROLE, CurrentUser
from .models import (
    PERSON_ROLES,
    AppUser,
    Dataset,
    DatasetPerson,
    Institution,
    InstitutionAdmin,
    Person,
    Station,
    UserRole,
)

INSTITUTION_FIELDS = [
    "name",
    "acronym",
    "unit",
    "address_line1",
    "address_line2",
    "zip",
    "city",
    "country",
    "lab_code",
    "ror_id",
]
PERSON_FIELDS = ["first_name", "last_name", "email", "orcid", "institution_id"]


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def institution_admin_ids(db: Session, institution_id: int) -> list[int]:
    return list(
        db.exec(
            select(InstitutionAdmin.user_id).where(
                InstitutionAdmin.institution_id == institution_id
            )
        )
    )


def can_edit_institution(
    db: Session, user: CurrentUser, institution_id: int | None
) -> bool:
    if user.is_admin:
        return True
    if institution_id is None:
        return False
    return user.id in institution_admin_ids(db, institution_id)


def can_edit_person(db: Session, user: CurrentUser, person: Person) -> bool:
    """The own details of a user (a person linked to an account) only by that user
    and the app admins; another person by its creator and the admins of its
    institution."""
    if user.is_admin:
        return True
    if person.user_id is not None:
        return person.user_id == user.id
    if person.created_by_user_id == user.id:
        return True
    return can_edit_institution(db, user, person.institution_id)


def admin_contacts(db: Session) -> list[str]:
    """The app admins, with their name and email when they entered their details."""
    admins = db.exec(
        select(AppUser)
        .join(UserRole, UserRole.user_id == AppUser.id)
        .where(UserRole.role == ADMIN_ROLE, AppUser.is_active)
        .order_by(AppUser.username)
    ).all()
    contacts = []
    for admin in admins:
        person = db.exec(select(Person).where(Person.user_id == admin.id)).first()
        if person is None:
            contacts.append(admin.username)
            continue
        name = f"{person.first_name} {person.last_name}"
        contacts.append(f"{name} ({person.email})" if person.email else name)
    return contacts


def dataset_organization(db: Session, dataset: Dataset) -> Institution | None:
    """The organization of a dataset: its own, else the institution of its station."""
    institution_id = dataset.institution_id
    if institution_id is None:
        station = db.get(Station, dataset.station_code)
        institution_id = station.institution_id if station else None
    return db.get(Institution, institution_id) if institution_id else None


def institution_label(institution: Institution | None) -> str:
    if institution is None:
        return ""
    parts = [institution.acronym or institution.name]
    if institution.unit:
        parts.append(institution.unit)
    return " / ".join(parts)


def person_label(person: Person) -> str:
    return f"{person.last_name}, {person.first_name}"


def save_institution(
    db: Session,
    user: CurrentUser,
    values: dict[str, Any],
    institution_id: int | None = None,
    admin_user_ids: list[int] | None = None,
) -> Institution:
    """Create or update an institution. The creator becomes its admin. Commits."""
    values = {field: _clean(values.get(field)) for field in INSTITUTION_FIELDS}
    if not values["name"]:
        raise ValueError("The institution name is required")

    if institution_id is None:
        institution = Institution(**values)
        db.add(institution)
        db.flush()
        db.add(InstitutionAdmin(institution_id=institution.id, user_id=user.id))
    else:
        institution = db.get(Institution, institution_id)
        if institution is None:
            raise LookupError("Institution not found")
        if not can_edit_institution(db, user, institution_id):
            raise PermissionError("You cannot edit this institution")
        for field, value in values.items():
            setattr(institution, field, value)
        db.add(institution)

    if admin_user_ids is not None and institution_id is not None:
        if not admin_user_ids:
            raise ValueError("An institution needs at least one admin")
        db.exec(
            delete(InstitutionAdmin).where(
                InstitutionAdmin.institution_id == institution.id
            )
        )
        for admin_id in dict.fromkeys(admin_user_ids):
            if db.get(AppUser, admin_id) is None:
                raise ValueError(f"Unknown user {admin_id}")
            db.add(InstitutionAdmin(institution_id=institution.id, user_id=admin_id))

    db.commit()
    db.refresh(institution)
    return institution


def save_person(
    db: Session,
    user: CurrentUser,
    values: dict[str, Any],
    person_id: int | None = None,
    is_me: bool = False,
) -> Person:
    """Create or update a person. With `is_me`, the person is the user's own. Commits."""
    values = {field: _clean(values.get(field)) for field in PERSON_FIELDS}
    if not values["first_name"] or not values["last_name"]:
        raise ValueError("First and last name are required")
    if values["institution_id"] is not None:
        values["institution_id"] = int(values["institution_id"])
        if db.get(Institution, values["institution_id"]) is None:
            raise ValueError("Unknown institution")

    own = db.exec(select(Person).where(Person.user_id == user.id)).first()
    if person_id is None:
        if is_me and own is not None:
            raise ValueError("You already have your own details, edit them instead")
        person = Person(
            **values,
            user_id=user.id if is_me else None,
            created_by_user_id=user.id,
        )
    else:
        person = db.get(Person, person_id)
        if person is None:
            raise LookupError("Person not found")
        if not can_edit_person(db, user, person):
            raise PermissionError("You cannot edit this person")
        for field, value in values.items():
            setattr(person, field, value)
        if is_me and person.user_id is None:
            if own is not None:
                raise ValueError("You already have your own details")
            person.user_id = user.id

    db.add(person)
    db.commit()
    db.refresh(person)
    return person


def delete_person(db: Session, user: CurrentUser, person_id: int) -> None:
    person = db.get(Person, person_id)
    if person is None:
        raise LookupError("Person not found")
    if not can_edit_person(db, user, person):
        raise PermissionError("You cannot delete this person")
    if db.exec(select(DatasetPerson).where(DatasetPerson.person_id == person_id)).first():
        raise ValueError("This person is named in datasets and cannot be deleted")
    db.delete(person)
    db.commit()


def delete_institution(db: Session, user: CurrentUser, institution_id: int) -> None:
    institution = db.get(Institution, institution_id)
    if institution is None:
        raise LookupError("Institution not found")
    if not can_edit_institution(db, user, institution_id):
        raise PermissionError("You cannot delete this institution")
    in_use = (
        db.exec(select(Person).where(Person.institution_id == institution_id)).first()
        or db.exec(select(Dataset).where(Dataset.institution_id == institution_id)).first()
        or db.exec(select(Station).where(Station.institution_id == institution_id)).first()
    )
    if in_use:
        raise ValueError(
            "This institution has persons, stations or datasets and cannot be deleted"
        )
    db.exec(
        delete(InstitutionAdmin).where(InstitutionAdmin.institution_id == institution_id)
    )
    db.delete(institution)
    db.commit()


def dataset_person_ids(db: Session, dataset_id: int) -> dict[str, list[int]]:
    """Ids of the persons of a dataset by role, in order."""
    rows = db.exec(
        select(DatasetPerson)
        .where(DatasetPerson.dataset_id == dataset_id)
        .order_by(DatasetPerson.position)
    ).all()
    return {
        role: [row.person_id for row in rows if row.role == role]
        for role in PERSON_ROLES
    }


def set_dataset_persons(
    db: Session, dataset_id: int, role: str, person_ids: list[int]
) -> None:
    """Replace the persons of a role of a dataset. Does not commit."""
    if role not in PERSON_ROLES:
        raise ValueError(f"Unknown role '{role}'")
    db.exec(
        delete(DatasetPerson).where(
            DatasetPerson.dataset_id == dataset_id, DatasetPerson.role == role
        )
    )
    for position, person_id in enumerate(dict.fromkeys(person_ids)):
        if db.get(Person, person_id) is None:
            raise ValueError(f"Unknown person {person_id}")
        db.add(
            DatasetPerson(
                dataset_id=dataset_id,
                person_id=person_id,
                role=role,
                position=position,
            )
        )
    db.flush()


def add_dataset_persons(
    db: Session, dataset_id: int, role: str, person_ids: list[int]
) -> None:
    """Add persons to a role of a dataset, after the ones it has (used by
    imports: the persons already there are kept). Does not commit."""
    if role not in PERSON_ROLES:
        raise ValueError(f"Unknown role '{role}'")
    current = db.exec(
        select(DatasetPerson).where(
            DatasetPerson.dataset_id == dataset_id, DatasetPerson.role == role
        )
    ).all()
    present = {row.person_id for row in current}
    position = max((row.position for row in current), default=-1) + 1
    for person_id in dict.fromkeys(person_ids):
        if person_id in present:
            continue
        if db.get(Person, person_id) is None:
            raise ValueError(f"Unknown person {person_id}")
        db.add(
            DatasetPerson(
                dataset_id=dataset_id, person_id=person_id, role=role, position=position
            )
        )
        position += 1
    db.flush()


# --- EBAS (NAS files)


def person_to_ebas(person: Person, institution: Institution | None) -> DataObject:
    inst = institution or Institution(name="")
    return DataObject(
        PS_LAST_NAME=person.last_name,
        PS_FIRST_NAME=person.first_name,
        PS_EMAIL=person.email,
        PS_ORG_NAME=inst.name or None,
        PS_ORG_ACR=inst.acronym,
        PS_ORG_UNIT=inst.unit,
        PS_ADDR_LINE1=inst.address_line1,
        PS_ADDR_LINE2=inst.address_line2,
        PS_ADDR_ZIP=inst.zip,
        PS_ADDR_CITY=inst.city,
        PS_ADDR_COUNTRY=inst.country,
        PS_ORCID=person.orcid,
    )


def institution_to_ebas(institution: Institution) -> DataObject:
    return DataObject(
        OR_CODE=institution.lab_code,
        OR_NAME=institution.name,
        OR_ACRONYM=institution.acronym,
        OR_UNIT=institution.unit,
        OR_ADDR_LINE1=institution.address_line1,
        OR_ADDR_LINE2=institution.address_line2,
        OR_ADDR_ZIP=institution.zip,
        OR_ADDR_CITY=institution.city,
        OR_ADDR_COUNTRY=institution.country,
    )


def _same(column, value: str | None):
    if value is None:
        return column.is_(None)
    return func.lower(column) == value.lower()


def find_or_create_institution(
    db: Session, values: dict[str, Any], user_id: int | None
) -> Institution | None:
    """The institution matching `values` (lab code, else name and unit), created if
    missing (the user becomes its admin). Existing institutions are not changed
    (only their admins can edit them). Does not commit."""
    values = {field: _clean(values.get(field)) for field in INSTITUTION_FIELDS}
    if not values["name"]:
        return None
    institution = None
    if values["lab_code"]:
        institution = db.exec(
            select(Institution).where(_same(Institution.lab_code, values["lab_code"]))
        ).first()
    if institution is None:
        institution = db.exec(
            select(Institution).where(
                _same(Institution.name, values["name"]),
                _same(Institution.unit, values["unit"]),
            )
        ).first()
    if institution is None:
        institution = Institution(**values)
        db.add(institution)
        db.flush()
        if user_id is not None:
            db.add(InstitutionAdmin(institution_id=institution.id, user_id=user_id))
    return institution


def find_or_create_person(
    db: Session, ps: dict[str, Any], user_id: int | None
) -> Person:
    """The person of EBAS person data (`PS_*`): matched by email, else by name;
    created if missing. With an email, the name only matches a person without
    email: a person with another email is someone else of the same name.
    Existing persons are not changed. Does not commit."""
    email = _clean(ps.get("PS_EMAIL"))
    first_name = _clean(ps.get("PS_FIRST_NAME")) or ""
    last_name = _clean(ps.get("PS_LAST_NAME")) or ""
    person = None
    if email:
        person = db.exec(select(Person).where(_same(Person.email, email))).first()
    if person is None:
        same_name = [
            _same(Person.first_name, first_name),
            _same(Person.last_name, last_name),
        ]
        if email:
            same_name.append(Person.email.is_(None))
        person = db.exec(select(Person).where(*same_name)).first()
    if person is not None:
        return person

    institution = find_or_create_institution(
        db,
        {
            "name": ps.get("PS_ORG_NAME"),
            "acronym": ps.get("PS_ORG_ACR"),
            "unit": ps.get("PS_ORG_UNIT"),
            "address_line1": ps.get("PS_ADDR_LINE1"),
            "address_line2": ps.get("PS_ADDR_LINE2"),
            "zip": ps.get("PS_ADDR_ZIP"),
            "city": ps.get("PS_ADDR_CITY"),
            "country": ps.get("PS_ADDR_COUNTRY"),
        },
        user_id,
    )
    person = Person(
        first_name=first_name,
        last_name=last_name,
        email=email,
        orcid=_clean(ps.get("PS_ORCID")),
        institution_id=institution.id if institution else None,
        created_by_user_id=user_id,
    )
    db.add(person)
    db.flush()
    return person


def institution_from_ebas(org: dict[str, Any]) -> dict[str, Any]:
    return {
        "lab_code": org.get("OR_CODE"),
        "name": org.get("OR_NAME"),
        "acronym": org.get("OR_ACRONYM"),
        "unit": org.get("OR_UNIT"),
        "address_line1": org.get("OR_ADDR_LINE1"),
        "address_line2": org.get("OR_ADDR_LINE2"),
        "zip": org.get("OR_ADDR_ZIP"),
        "city": org.get("OR_ADDR_CITY"),
        "country": org.get("OR_ADDR_COUNTRY"),
    }
