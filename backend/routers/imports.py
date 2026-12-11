import logging
import re
from datetime import UTC, datetime
from io import BytesIO, StringIO

import pandas as pd
from avoca.bindings.ebas import NasDataType, nas_data_type, nas_to_avoca
from avoca.bindings.qa_tool import read_empaqatool
from avoca.utils import compounds_from_df
from ebas.io.file import nasa_ames
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..auth.permissions import PERM_IMPORT, CurrentUser
from ..dataset_storage import (
    create_dataset_tables,
    get_dataset_variables,
    insert_dataset,
    remove_dataset,
    merge_dataset_metadata,
    merge_qa_blocks,
    save_dataset_variables,
    set_station_metadata,
    validate_substance_names,
)
from ..db import get_db
from ..generic_nas import read_generic_file
from ..models import DATASET_NAME_MAX_LEN, GENERIC_DATA_TYPE, PERSON_ROLES, Dataset
from ..nas_metadata import (
    FIELDS,
    STATION_KEYS,
    metadata_from_nas,
    nas_metadata_columns,
    qa_blocks_from_nas,
)
from ..people import (
    find_or_create_institution,
    find_or_create_person,
    institution_from_ebas,
    add_dataset_persons,
)
from ..stations import delete_station, find_station, get_or_create_station
from ..web import (
    LOCK_CONFLICT_MESSAGE,
    DatasetAction,
    _ensure_unlocked,
    _json_response,
    _normalize_datetime,
    api_user,
    is_lock_conflict,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _parse_csv(data: BytesIO, date_format: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read an uploaded CSV file: returns the data and the EBAS flags of each point."""
    try:
        # utf-8-sig: ignore the byte order mark Excel puts at the start
        text = data.getvalue().decode("utf-8-sig")
    except UnicodeDecodeError as ex:
        raise ValueError("The CSV file must be UTF-8 encoded") from ex

    # Find the header row (lines before it are comments)
    lines = text.splitlines()
    for row_id, line in enumerate(lines):
        if line.lower().startswith("start"):
            break
    else:
        raise ValueError("Could not find the header row (starting with 'Start').")
    _check_header_and_rows(lines[row_id], lines[row_id + 1 :])

    try:
        df, df_flags = read_empaqatool(
            StringIO("\n".join(lines[row_id:])),
            date_format=date_format,
            header=0,
            ebas_flags=True,
            # Values flagged invalid are data too (exported as they are)
            keep_invalid_values=True,
        )
    except Exception as ex:
        # Check the message, if it is time formatting issue
        if "time" in str(ex).lower():
            # Keep only the first sentence since pandas add other informations not user friendly
            # Don't use split(".") because might have '.' in the time format
            raise ValueError("Time format error: " + str(ex).split(". ")[0]) from ex
        raise ex

    return df, df_flags


def _check_date_format(date_format: str) -> None:
    """Refuse (ValueError) a date format which can't read the file:
    - without % codes (e.g. 'YYYY-mm-dd'): the error when reading the file doesn't
      say the format is wrong
    - with a code twice (e.g. '%Y-%M-%d %H:%M', %M for the month): pandas fails
      with an error about its regular expression (a 500)"""
    if "%" not in date_format:
        raise ValueError(
            f"Invalid date format '{date_format}': use Python codes starting with "
            "%, e.g. '%Y-%m-%d %H:%M:%S' for 2023-05-17 09:30:01 (see the custom "
            "format link for all codes)."
        )
    # (%% is a literal %, not a code)
    codes = re.findall(r"%(.)", date_format.replace("%%", ""))
    repeated = sorted({code for code in codes if codes.count(code) > 1})
    if repeated:
        hint = " (%m is the month, %M the minute)" if {"m", "M"} & set(repeated) else ""
        raise ValueError(
            f"Invalid date format '{date_format}': "
            f"{', '.join('%' + code for code in repeated)} used more than once{hint}."
        )


def _check_header_and_rows(header: str, rows: list[str]) -> None:
    """Refuse (ValueError) a CSV file without the Start and End columns (named as
    avoca reads them) or without data rows, which avoca would fail on."""
    columns = header.split(";")
    missing = [
        name
        for name in ("Start", "End")
        if name not in columns and name.lower() not in columns
    ]
    if missing:
        raise ValueError(
            "The header row must have the columns Start and End (End can be "
            f"empty): {' and '.join(missing)} not found."
        )
    if not any(row.strip() for row in rows):
        raise ValueError("The file has no data rows after the header row.")


# Shown instead of the database error (which would show SQL)
CONCURRENT_IMPORT_MESSAGE = (
    "Another import changed the same dataset at the same moment: "
    "import the file again."
)


def _import_failure(ex: Exception, what: str) -> HTTPException:
    """The answer to a failed import, logged with its traceback. Only the messages
    about the file (ValueError: 400) are shown; the text of other errors can hold
    SQL or internal details: 409 when another import created the same dataset,
    substance or flags at the same moment (IntegrityError), or another request
    held the rows the import writes (MySQL lock wait timeout or deadlock), else
    500."""
    logger.exception(f"{what} failed: {ex}")
    if isinstance(ex, ValueError):
        return HTTPException(status_code=400, detail=f"{what} failed: {ex}")
    if isinstance(ex, IntegrityError):
        return HTTPException(status_code=409, detail=CONCURRENT_IMPORT_MESSAGE)
    if is_lock_conflict(ex):
        return HTTPException(status_code=409, detail=LOCK_CONFLICT_MESSAGE)
    return HTTPException(
        status_code=500,
        detail=f"{what} failed because of an unexpected error. "
        "The administrators can find it in the server log.",
    )


def _lock_again(db: Session, existing: Dataset | None):
    """For `insert_dataset`: new data columns commit on MySQL, releasing the lock
    of a re-imported dataset. Lock it again before anything is written (else a
    flag set meanwhile could deadlock with the import), refusing the import if
    it was locked meanwhile."""
    if existing is None:
        return None
    return lambda: _ensure_unlocked(db, existing, action=DatasetAction.REIMPORTED)


def _discard_failed_import(
    db: Session, new_dataset_id: int | None, new_station_code: str | None = None
) -> None:
    """Undo a failed import. A dataset or station created by it is removed
    completely: MySQL commits on schema changes, so a rollback alone would leave
    them behind."""
    db.rollback()
    if new_dataset_id is None and new_station_code is None:
        return
    try:
        if new_dataset_id is not None:
            remove_dataset(db, new_dataset_id)
        if new_station_code is not None:
            delete_station(db, new_station_code)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception(
            f"Could not remove dataset {new_dataset_id} / station "
            f"{new_station_code} of a failed import"
        )


@router.post("/Import/ImportCSV")
def import_csv(
    csvFile: UploadFile = File(...),
    dateFormat: str = Form("%Y-%m-%d %H:%M:%S"),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_IMPORT)),
) -> JSONResponse:
    new_dataset_id = None
    new_station_code = None
    try:
        # (the extension in any case, as the import page accepts it)
        stem = re.sub(r"\.csv$", "", csvFile.filename or "", flags=re.IGNORECASE)
        parts = stem.split("_")
        if len(parts) != 3:
            raise ValueError(
                "Invalid filename provided, should be in format "
                "[station]_[dataset]_[revision]"
            )

        station, dataset_date, revision_date = parts
        if not user.can(PERM_IMPORT, station):
            raise HTTPException(
                status_code=403,
                detail=f"You don't have the right to import data for station '{station}'",
            )

        def parse_date(s: str, fields: str) -> datetime:
            try:
                return datetime.strptime(s, "%Y%m%d").replace(tzinfo=UTC)
            except ValueError as ex:
                raise ValueError(
                    f"Invalid date format in filename for {fields}: "
                    f"Expected YYYYMMDD, got '{s}'. Error: {ex}"
                ) from ex

        dataset_date = parse_date(dataset_date, "dataset date")
        revision_date = parse_date(revision_date, "revision date")

        # After the checks of the request (file name, rights): about the contents
        _check_date_format(dateFormat)
        contents = csvFile.file.read()
        data = BytesIO(contents)
        df, df_flags = _parse_csv(data, dateFormat)

        logger.info(f"{df.head()}")

        substances = compounds_from_df(df)

        station_row, station_created = get_or_create_station(db, station)
        # The station's own code: the file name may differ in case
        station = station_row.code
        if station_created:
            new_station_code = station

        existing = db.scalar(
            select(Dataset).where(
                Dataset.station_code == station,
                Dataset.start_date == dataset_date,
                Dataset.revision == revision_date,
            )
        )

        if existing:
            _ensure_unlocked(db, existing, action=DatasetAction.REIMPORTED)
            if existing.data_type == GENERIC_DATA_TYPE:
                raise ValueError(
                    f"Dataset '{existing.name}' has data of another instrument than "
                    "a gas chromatograph: import its NAS files, not a CSV file"
                )
        # After the check above: the CSV export of such a dataset has other names
        validate_substance_names(substances)
        if existing:
            dataset = existing
        else:
            dataset = Dataset(
                name=stem,
                station_code=station,
                revision=revision_date,
                start_date=dataset_date,
                creation_date=datetime.now(UTC),
            )

            db.add(dataset)
            db.flush()
            new_dataset_id = dataset.id
            create_dataset_tables(db, dataset.id)

        insert_dataset(
            db,
            dataset,
            df,
            substances,
            created_by=user.username,
            ebas_flags=df_flags,
            after_schema_change=_lock_again(db, existing),
        )
        db.commit()

        return _json_response("CSV file imported")
    except HTTPException:
        _discard_failed_import(db, new_dataset_id, new_station_code)
        raise
    except Exception as ex:
        _discard_failed_import(db, new_dataset_id, new_station_code)
        raise _import_failure(ex, "Importing the CSV file") from ex


@router.post("/Import/ImportNas")
def import_nas(
    nasFile: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_IMPORT)),
) -> JSONResponse:
    new_dataset_id = None
    new_station_code = None
    try:
        filename = nasFile.filename or "import.nas"
        payload = nasFile.file.read()
        if not payload:
            raise HTTPException(status_code=400, detail="Uploaded NAS file is empty")

        nas = nasa_ames.EbasNasaAmes()

        try:
            nas_stream = StringIO(payload.decode("utf-8"))
            nas.read(nas_stream)
        except Exception as ex:
            logger.exception("Error parsing NAS file with ebas tool")
            raise ValueError(
                "Error parsing NAS file: try to upload it to the ebas tool to see the problem"
            ) from ex

        station = nas.metadata.get("station_code")
        logger.debug(f"Extracted station code from NAS metadata: {station}")
        if not station:
            raise ValueError("NAS file does not define a station code")
        if not user.can(PERM_IMPORT, station):
            raise HTTPException(
                status_code=403,
                detail=f"You don't have the right to import data for station '{station}'",
            )
        # The station's own code: the file's may differ in case
        known_station = find_station(db, station)
        if known_station:
            station = known_station.code
        start_date = _normalize_datetime(nas.metadata.get("startdate"))
        revision_date = _normalize_datetime(nas.metadata.get("revdate"))

        existing = db.scalar(
            select(Dataset).where(
                Dataset.station_code == station,
                Dataset.start_date == start_date,
                Dataset.revision == revision_date,
            )
        )

        if existing:
            _ensure_unlocked(db, existing, action=DatasetAction.REIMPORTED)

        data_type = nas_data_type(nas)
        generic = data_type == NasDataType.GENERIC
        if existing and generic != (existing.data_type == GENERIC_DATA_TYPE):
            raise ValueError(
                f"The file has {'other' if generic else 'gas chromatograph'} data, "
                f"dataset '{existing.name}' has "
                f"{'other' if not generic else 'gas chromatograph'} data: "
                "they can't be in one dataset"
            )

        row_flags = None
        # The column of the app of each variable of the file (None: GC default)
        columns = None
        notes: list[str] = []
        if generic:
            generic_file = read_generic_file(
                nas, get_dataset_variables(db, existing.id) if existing else []
            )
            df = generic_file.df
            df_flags = generic_file.column_flags
            row_flags = generic_file.row_flags
            substances = generic_file.substances
            columns = generic_file.columns
            notes = generic_file.notes
        else:
            df, df_flags = nas_to_avoca(nas, ebas_flags=True)
            substances = compounds_from_df(df)
            # Rename conc to var
            df = df.rename(
                columns={"C": "conc"},
                level=1,
            )
            df = df.rename(
                columns={f"{k}_datetime": f"datetime_{k}" for k in ["start", "end"]},
                level=1,
            )
        validate_substance_names(substances)

        if existing:
            dataset = existing
        else:
            station_row, station_created = get_or_create_station(db, station)
            station = station_row.code
            if station_created:
                new_station_code = station
            dataset_name = filename
            if len(dataset_name) > DATASET_NAME_MAX_LEN:
                dataset_name = dataset_name[:DATASET_NAME_MAX_LEN]
            dataset = Dataset(
                name=dataset_name,
                station_code=station,
                revision=revision_date,
                start_date=start_date,
                creation_date=datetime.now(UTC),
            )
            db.add(dataset)
            db.flush()
            new_dataset_id = dataset.id
            create_dataset_tables(db, dataset.id)

        dataset_id = dataset.id
        if dataset_id is None:
            raise ValueError("Could not create dataset")

        insert_dataset(
            db,
            dataset,
            df,
            substances,
            created_by=user.username,
            ebas_flags=df_flags,
            after_schema_change=_lock_again(db, existing),
            row_flags=row_flags,
        )
        # After the data: inserting it may change the schema, which commits on MySQL
        dataset.data_type = data_type.value
        db.add(dataset)
        if generic:
            save_dataset_variables(db, dataset_id, generic_file.variables)

        # Station values only fill in what the station doesn't have yet
        rows = metadata_from_nas(nas, columns)
        if generic:
            # The unit of a variable is stored with it (DatasetVariable), and
            # can't be edited for a single column
            rows = [row for row in rows if row[0] is None or FIELDS[row[2]].per_column]
        set_station_metadata(
            db,
            station,
            {key: value for substance, _, key, value in rows if key in STATION_KEYS and substance is None},
            replace=False,
        )
        # A re-import keeps what the file doesn't have (e.g. edited on the Manage
        # page); the file's values win on conflicts
        merge_dataset_metadata(
            db,
            dataset_id,
            [row for row in rows if row[2] not in STATION_KEYS],
            nas_metadata_columns(nas, columns),
        )
        merge_qa_blocks(db, dataset_id, qa_blocks_from_nas(nas, columns))
        if nas.metadata.get("org"):
            institution = find_or_create_institution(
                db, institution_from_ebas(nas.metadata.org), user.id
            )
            dataset.institution_id = institution.id if institution else None
            db.add(dataset)
        for role in PERSON_ROLES:
            persons = [
                find_or_create_person(db, ps, user.id)
                for ps in nas.metadata.get(role) or []
            ]
            add_dataset_persons(db, dataset_id, role, [p.id for p in persons])

        db.commit()
        return _json_response(
            f"NAS file imported as dataset '{dataset.name}' with id {dataset.id}"
            + "".join(f". {note}" for note in notes)
        )
    except HTTPException:
        _discard_failed_import(db, new_dataset_id, new_station_code)
        raise
    except Exception as ex:
        _discard_failed_import(db, new_dataset_id, new_station_code)
        raise _import_failure(ex, "Importing the NAS file") from ex
