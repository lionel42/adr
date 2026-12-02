from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..auth.permissions import PERM_QA, CurrentUser
from ..db import get_db
from ..ebas_masterdata import ebas_organizations
from ..models import AppUser, Institution, Person
from ..people import (
    INSTITUTION_FIELDS,
    PERSON_FIELDS,
    can_edit_institution,
    can_edit_person,
    delete_institution,
    delete_person,
    institution_admin_ids,
    institution_label,
    save_institution,
    save_person,
)
from ..web import _json_response, api_user

router = APIRouter()


def _run(db: Session, action: Callable[[], Any]) -> Any:
    """Run an action of `people`; its errors roll back and become HTTP errors."""
    status = {PermissionError: 403, LookupError: 404, ValueError: 400}
    try:
        return action()
    except (PermissionError, LookupError, ValueError) as ex:
        db.rollback()
        code = next(code for error, code in status.items() if isinstance(ex, error))
        raise HTTPException(status_code=code, detail=str(ex)) from ex


@router.get("/People/GetData")
def get_people(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    institutions = {
        institution.id: institution
        for institution in db.exec(select(Institution).order_by(Institution.name))
    }
    users = {
        app_user.id: app_user.username
        for app_user in db.exec(select(AppUser).order_by(AppUser.username))
    }
    persons = db.exec(select(Person).order_by(Person.last_name, Person.first_name))
    return JSONResponse(
        {
            "me": {
                "id": user.id,
                "is_admin": user.is_admin,
                "person_id": db.exec(
                    select(Person.id).where(Person.user_id == user.id)
                ).first(),
            },
            "users": [{"id": uid, "username": name} for uid, name in users.items()],
            "institutions": [
                {
                    "id": institution.id,
                    **{field: getattr(institution, field) for field in INSTITUTION_FIELDS},
                    "label": institution_label(institution),
                    "admins": institution_admin_ids(db, institution.id),
                    "can_edit": can_edit_institution(db, user, institution.id),
                }
                for institution in institutions.values()
            ],
            "persons": [
                {
                    "id": person.id,
                    **{field: getattr(person, field) for field in PERSON_FIELDS},
                    "institution": institution_label(
                        institutions.get(person.institution_id)
                    ),
                    "username": users.get(person.user_id),
                    "can_edit": can_edit_person(db, user, person),
                }
                for person in persons
            ],
        }
    )


def _length(model: type, column: str) -> int:
    """The length of a text column: longer values are refused (422) before
    reaching the database, which refuses them with an error (MySQL)."""
    return model.__table__.c[column].type.length


class PersonUpdate(BaseModel):
    id: int | None = None
    first_name: str = Field("", max_length=_length(Person, "first_name"))
    last_name: str = Field("", max_length=_length(Person, "last_name"))
    email: str | None = Field(None, max_length=_length(Person, "email"))
    orcid: str | None = Field(None, max_length=_length(Person, "orcid"))
    institution_id: int | None = None
    is_me: bool = False


@router.post("/People/SavePerson")
def save_person_endpoint(
    update: PersonUpdate,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    person = _run(
        db,
        lambda: save_person(
            db, user, update.model_dump(), person_id=update.id, is_me=update.is_me
        )
    )
    return JSONResponse({"success": True, "message": "Person saved", "id": person.id})


class InstitutionUpdate(BaseModel):
    id: int | None = None
    name: str = Field("", max_length=_length(Institution, "name"))
    acronym: str | None = Field(None, max_length=_length(Institution, "acronym"))
    unit: str | None = Field(None, max_length=_length(Institution, "unit"))
    address_line1: str | None = Field(
        None, max_length=_length(Institution, "address_line1")
    )
    address_line2: str | None = Field(
        None, max_length=_length(Institution, "address_line2")
    )
    zip: str | None = Field(None, max_length=_length(Institution, "zip"))
    city: str | None = Field(None, max_length=_length(Institution, "city"))
    country: str | None = Field(None, max_length=_length(Institution, "country"))
    lab_code: str | None = Field(None, max_length=_length(Institution, "lab_code"))
    ror_id: str | None = Field(None, max_length=_length(Institution, "ror_id"))
    admins: list[int] | None = None


@router.post("/People/SaveInstitution")
def save_institution_endpoint(
    update: InstitutionUpdate,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    institution = _run(
        db,
        lambda: save_institution(
            db,
            user,
            update.model_dump(),
            institution_id=update.id,
            admin_user_ids=update.admins,
        )
    )
    return JSONResponse(
        {"success": True, "message": "Institution saved", "id": institution.id}
    )


@router.delete("/People/DeletePerson")
def delete_person_endpoint(
    id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    _run(db, lambda: delete_person(db, user, id))
    return _json_response("Person deleted")


@router.delete("/People/DeleteInstitution")
def delete_institution_endpoint(
    id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    _run(db, lambda: delete_institution(db, user, id))
    return _json_response("Institution deleted")


@router.get("/People/EbasOrganizations", dependencies=[Depends(api_user(PERM_QA))])
def ebas_organizations_endpoint() -> JSONResponse:
    """The organizations EBAS knows (by lab code), to fill in an institution."""
    return JSONResponse(ebas_organizations())
