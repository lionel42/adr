import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel
from sqlmodel import Session, select

from ..auth.permissions import PERM_DELETE, PERM_IMPORT, PERM_QA, CurrentUser
from ..dataset_storage import (
    get_dataset_metadata,
    get_qa_blocks,
    qa_blocks_as_values,
    get_station_metadata,
    list_dataset_columns,
    remove_dataset,
    replace_dataset_metadata,
    replace_qa_blocks,
    set_station_metadata,
)
from ..db import get_db
from ..models import GENERIC_DATA_TYPE, Dataset, Institution, Person, Station
from ..ebas_masterdata import (
    dependent_suggestions,
    descriptions,
    ebas_organizations,
    ebas_station,
    suggestions,
)
from ..nas_metadata import (
    FIELDS,
    QA_FIELDS,
    QaBlockValues,
    REQUIRED_KEYS,
    STATION_KEYS,
    get_field,
    normalize_value,
)
from ..people import (
    dataset_person_ids,
    institution_label,
    person_label,
    set_dataset_persons,
)
from ..web import (
    DatasetAction,
    PageAccessDenied,
    _dataset_access_allowed,
    _ensure_dataset_access,
    _ensure_unlocked,
    _json_response,
    _parse_dataset_id,
    api_user,
    page_user,
)
from .export import nas_missing_metadata
from .pages import _manage_page

router = APIRouter()


@router.delete("/Manage/DeleteDataset")
def delete_dataset(
    dataset_id: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_DELETE)),
) -> Response:
    dataset_id = _parse_dataset_id(dataset_id)

    dataset = db.scalar(select(Dataset).where(Dataset.id == dataset_id))
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    _ensure_dataset_access(
        user,
        dataset,
        PERM_DELETE,
        error_detail="You don't have the right to delete this dataset",
    )
    # Locking protects a dataset from deletion too: unlock it first
    _ensure_unlocked(db, dataset, action=DatasetAction.DELETED)

    remove_dataset(db, dataset_id)
    db.commit()

    return Response(status_code=200)


@router.post("/Manage/SetDatasetLocked")
def set_dataset_locked(
    dataset_id: str = Form(...),
    locked: bool = Form(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_DELETE)),
) -> JSONResponse:
    dataset_id = _parse_dataset_id(dataset_id)

    dataset = db.scalar(select(Dataset).where(Dataset.id == dataset_id))
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    _ensure_dataset_access(
        user,
        dataset,
        PERM_DELETE,
        error_detail="You don't have the right to lock/unlock this dataset",
    )

    dataset.locked = locked
    db.add(dataset)
    db.commit()

    return _json_response(
        f"Dataset '{dataset.name}' is now {'locked' if locked else 'unlocked'}"
    )


def _metadata_payload(db: Session, user: CurrentUser, dataset: Dataset) -> dict:
    persons = db.exec(select(Person).order_by(Person.last_name, Person.first_name))
    institutions = db.exec(select(Institution).order_by(Institution.name))
    missing = nas_missing_metadata(db, dataset)
    station = db.get(Station, dataset.station_code)
    station_values = get_station_metadata(db, dataset.station_code)
    other_datasets = db.exec(
        select(Dataset)
        .where(Dataset.station_code == dataset.station_code, Dataset.id != dataset.id)
        .order_by(Dataset.start_date)
    )
    return {
        "dataset": {
            "id": dataset.id,
            "name": dataset.name,
            "station": dataset.station_code,
            "locked": dataset.locked,
        },
        "can_edit": not dataset.locked
        and _dataset_access_allowed(user, dataset, PERM_IMPORT),
        "fields": [
            {
                "key": field.key,
                "tag": field.tag,
                "global": field.is_global,
                "column": field.per_column,
                "required": field.required,
            }
            for field in FIELDS.values()
            if not field.station
        ],
        # Shown read-only: edited per station
        "station_values": [
            {"tag": FIELDS[key].tag, "value": station_values[key]}
            for key in STATION_KEYS
            if key in station_values
        ],
        "columns": [
            {"substance": substance, "variable": variable}
            for substance, variable in list_dataset_columns(db, dataset)
        ],
        "values": [
            {"substance": substance, "variable": variable, "key": key, "value": value}
            for substance, variable, key, value in get_dataset_metadata(db, dataset.id)
        ],
        # The fields of a QA block, in the order of the NAS header
        "qa_fields": [{"key": field.key, "tag": field.tag} for field in QA_FIELDS.values()],
        # A column block's parent: the index of the global block it overrides
        "qa_blocks": [
            {
                "substance": block.substance,
                "variable": block.variable,
                "values": block.values,
                "parent": block.parent,
            }
            for block in qa_blocks_as_values(get_qa_blocks(db, dataset.id))
        ],
        "institution_id": dataset.institution_id,
        # Organization used when the dataset has none
        "station_institution": institution_label(
            db.get(Institution, station.institution_id)
            if station and station.institution_id
            else None
        ),
        **dataset_person_ids(db, dataset.id),
        "persons": [
            {
                "id": person.id,
                "label": person_label(person),
            }
            for person in persons
        ],
        "institutions": [
            {"id": institution.id, "label": institution_label(institution)}
            for institution in institutions
        ],
        "other_datasets": [
            {"id": other.id, "name": other.name} for other in other_datasets
        ],
        "missing": missing,
        # Required fields still to fill in (not derived from other values)
        "missing_keys": [key for key in REQUIRED_KEYS if FIELDS[key].tag in missing],
    }


@router.get("/Manage/GetDatasetMetadata")
def get_dataset_metadata_endpoint(
    dataset_id: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    dataset = db.get(Dataset, _parse_dataset_id(dataset_id))
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    _ensure_dataset_access(user, dataset, PERM_QA)
    return JSONResponse(_metadata_payload(db, user, dataset))


class MetadataValue(BaseModel):
    substance: str | None = None
    variable: str | None = None
    key: str
    value: str


class QaBlockUpdate(BaseModel):
    substance: str | None = None
    variable: str | None = None
    # QA field key -> text; empty texts are not set
    values: dict[str, str] = {}
    # For a column block overriding a global block: that block's index in qa_blocks
    parent: int | None = None


class DatasetMetadataUpdate(BaseModel):
    dataset_id: int
    values: list[MetadataValue]
    qa_blocks: list[QaBlockUpdate] = []
    institution_id: int | None = None
    originator: list[int] = []
    submitter: list[int] = []


def _generic_matrix_errors(
    db: Session, dataset: Dataset, rows: list, row_indexes: list[int]
) -> list[dict]:
    """The changes of the matrix of a generic dataset, refused: the matrix of
    each variable is part of what the variable is, set at import (see
    generic_nas), and written with it in the NAS export."""
    stored = {
        (substance, variable): value
        for substance, variable, key, value in get_dataset_metadata(db, dataset.id)
        if key == "matrix"
    }
    message = (
        "The matrix of a dataset imported from NAS files of any kind is set by "
        "its files: it can't be changed"
    )
    errors = []
    kept = set()
    for (substance, variable, key, value), index in zip(rows, row_indexes):
        if key != "matrix":
            continue
        kept.add((substance, variable))
        if stored.get((substance, variable)) != value:
            errors.append({"index": index, "message": message})
    if set(stored) - kept:
        raise HTTPException(status_code=400, detail=f"{message} (nor removed)")
    return errors


@router.post("/Manage/SaveDatasetMetadata")
def save_dataset_metadata(
    update: DatasetMetadataUpdate,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_IMPORT)),
) -> JSONResponse:
    """Replace the metadata, QA blocks, persons and organization of a dataset.

    Invalid values are reported per value (`errors`: index in `values` and message;
    `qa_errors`: index in `qa_blocks`, field key and message) and nothing is saved.
    """
    dataset = db.get(Dataset, update.dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    _ensure_dataset_access(
        user,
        dataset,
        PERM_IMPORT,
        error_detail="You need the import right to edit the metadata of this dataset",
    )
    _ensure_unlocked(db, dataset)

    columns = set(list_dataset_columns(db, dataset))
    rows = []
    row_indexes = []
    errors = []
    for index, item in enumerate(update.values):
        try:
            is_column = item.substance is not None
            get_field(item.key, column=is_column)
            if is_column and (item.substance, item.variable) not in columns:
                raise ValueError(
                    f"The dataset has no column {item.substance}/{item.variable}"
                )
            value = normalize_value(item.key, item.value)
        except ValueError as ex:
            errors.append({"index": index, "message": str(ex)})
            continue
        rows.append((item.substance, item.variable if is_column else None, item.key, value))
        row_indexes.append(index)
    if dataset.data_type == GENERIC_DATA_TYPE:
        errors.extend(_generic_matrix_errors(db, dataset, rows, row_indexes))

    qa_blocks = []
    qa_errors = []
    # Index in update.qa_blocks -> index in qa_blocks (empty blocks are left out)
    kept_index = {}

    def qa_error(index: int, message: str, key: str | None = None) -> None:
        qa_errors.append({"index": index, "key": key, "message": message})

    for index, block in enumerate(update.qa_blocks):
        is_column = block.substance is not None
        if is_column and (block.substance, block.variable) not in columns:
            qa_error(index, f"The dataset has no column {block.substance}/{block.variable}")
            continue
        parent = block.parent if is_column else None
        if parent is not None and not (
            0 <= parent < len(update.qa_blocks)
            and update.qa_blocks[parent].substance is None
        ):
            qa_error(index, "A column block can only override a global QA block")
            continue
        values = {}
        for key, text in block.values.items():
            if not text.strip():
                continue
            try:
                if key not in QA_FIELDS:
                    raise ValueError(f"Unknown QA field '{key}'")
                values[key] = normalize_value(key, text)
            except ValueError as ex:
                qa_errors.append({"index": index, "key": key, "message": str(ex)})
        # A block without any value is not kept
        if values:
            kept_index[index] = len(qa_blocks)
            qa_blocks.append(
                QaBlockValues(
                    block.substance, block.variable if is_column else None, values, parent
                )
            )
    for qa_block in qa_blocks:
        if qa_block.parent is not None:
            if qa_block.parent not in kept_index:
                qa_error(qa_block.parent, "Empty, but a column block overrides it")
            else:
                qa_block.parent = kept_index[qa_block.parent]

    if errors or qa_errors:
        return JSONResponse(
            {
                "success": False,
                "message": "Some metadata values are invalid",
                "errors": errors,
                "qa_errors": qa_errors,
            },
            status_code=400,
        )

    if update.institution_id is not None and not db.get(
        Institution, update.institution_id
    ):
        raise HTTPException(status_code=400, detail="Unknown institution")
    try:
        set_dataset_persons(db, dataset.id, "originator", update.originator)
        set_dataset_persons(db, dataset.id, "submitter", update.submitter)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    replace_dataset_metadata(db, dataset.id, rows)
    replace_qa_blocks(db, dataset.id, qa_blocks)
    dataset.institution_id = update.institution_id
    db.add(dataset)
    db.commit()

    return JSONResponse(
        {
            "success": True,
            "message": "Metadata saved",
            **_metadata_payload(db, user, dataset),
        }
    )


def _station_metadata_page(
    request: Request,
    db: Session,
    user: CurrentUser,
    station: Station,
    values: dict[str, str],
    errors: dict[str, str] | None = None,
    saved: bool = False,
):
    return _manage_page(
        request,
        db,
        user,
        "station_metadata.html",
        "stations",
        f"Station {station.code}",
        station=station,
        fields=[FIELDS[key] for key in STATION_KEYS],
        values=values,
        errors=errors or {},
        saved=saved,
        # Platform code: derived by ebas-io from EBAS station codes
        derived_platform=bool(re.fullmatch(r"[A-Z]{2}\d{4}[A-Z]", station.code)),
        can_edit=user.can(PERM_IMPORT, station.code),
    )


@router.get(
    "/Manage/StationMetadata",
    response_class=HTMLResponse,
)
def station_metadata_page(
    request: Request,
    code: str,
    saved: str | None = None,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(page_user),
):
    if not user.can(PERM_QA, code):
        raise PageAccessDenied(
            RedirectResponse(url="/Authenticate/AccessDenied", status_code=303)
        )
    station = db.get(Station, code)
    if station is None:
        raise HTTPException(status_code=404, detail="Station not found")
    return _station_metadata_page(
        request, db, user, station, get_station_metadata(db, code), saved=bool(saved)
    )


async def _form_values(request: Request) -> dict[str, str]:
    return {key: str(value) for key, value in (await request.form()).items()}


@router.post("/Manage/SaveStationMetadata")
def save_station_metadata(
    request: Request,
    form: dict[str, str] = Depends(_form_values),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user()),
):
    """Replace the metadata of a station by the form's values (empty = not set).

    Needs the import right on the station. Invalid values are shown on the page and
    nothing is saved.
    """
    station = db.get(Station, form.get("code", ""))
    if station is None:
        raise HTTPException(status_code=404, detail="Station not found")
    if not user.can(PERM_IMPORT, station.code):
        raise HTTPException(
            status_code=403,
            detail="You need the import right to edit the metadata of this station",
        )

    values = {
        key: form.get(key, "").strip() for key in STATION_KEYS if form.get(key, "").strip()
    }
    normalized = {}
    errors = {}
    for key, text in values.items():
        try:
            get_field(key, station=True)
            normalized[key] = normalize_value(key, text)
        except ValueError as ex:
            errors[key] = str(ex)
    if errors:
        return _station_metadata_page(request, db, user, station, values, errors)

    set_station_metadata(db, station.code, normalized)
    db.commit()
    return RedirectResponse(
        url=f"/Manage/StationMetadata?code={quote(station.code)}&saved=1",
        status_code=303,
    )


@router.get("/Manage/MetadataSuggestions", dependencies=[Depends(api_user())])
def metadata_suggestions() -> JSONResponse:
    """Values EBAS allows (or uses) for metadata fields, to suggest while typing, and
    the explanations EBAS has for some of them."""
    return JSONResponse(
        {
            "lists": suggestions(),
            "dependent": dependent_suggestions(),
            "descriptions": descriptions(),
        }
    )


@router.get("/Manage/EbasStation", dependencies=[Depends(api_user())])
def ebas_station_endpoint(code: str) -> JSONResponse:
    """The station metadata EBAS has for a station code (`found` false if unknown)."""
    station = ebas_station(code)
    if station is None:
        return JSONResponse({"found": False})
    organization = next(
        (org for org in ebas_organizations() if org["lab_code"] == station["lab_code"]),
        None,
    )
    return JSONResponse(
        {
            "found": True,
            "values": station["values"],
            "lab_code": station["lab_code"],
            "organization": organization["name"] if organization else None,
        }
    )
