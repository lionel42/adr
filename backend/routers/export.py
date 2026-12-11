from io import StringIO
from urllib.parse import quote

import pandas as pd
from avoca.bindings.ebas import EbasNasaAmes, NasDataType
from avoca.bindings.ebas import set_dataframe as set_nas_dataframe
from avoca.bindings.qa_tool import export_EmpaQATool
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from sqlmodel import Session

from ..auth.permissions import PERM_QA, CurrentUser
from ..dataset_storage import (
    get_dataset_metadata,
    get_dataset_variables,
    get_qa_blocks,
    get_station_metadata,
    qa_blocks_as_values,
    read_dataset,
)
from ..db import get_db
from ..generic_nas import check_generic_columns, set_generic_dataframe
from ..models import (
    GENERIC_DATA_TYPE,
    Dataset,
    Institution,
    Person,
)
from ..nas_metadata import apply_metadata, apply_qa_blocks, missing_fields
from ..people import (
    dataset_organization,
    dataset_person_ids,
    institution_to_ebas,
    person_to_ebas,
)
from ..web import _ensure_dataset_access, _parse_dataset_id, api_user

router = APIRouter()


def _download_headers(file_name: str) -> dict[str, str]:
    """Download as `file_name`, encoded (RFC 6266), so any character is safe;
    read back by `GetFileNameFromHttpResponse` (frontend/js/site.js)."""
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(file_name)}"}


def _dataset_for_export(
    dataset_id: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> Dataset:
    """The dataset to export: 404 if missing, 403 without QA right on its station."""
    dataset = db.get(Dataset, _parse_dataset_id(dataset_id))
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    _ensure_dataset_access(user, dataset, PERM_QA)
    return dataset


# Variables of level 0 data (NAS): peak areas, widths, retention times and
# calibration concentrations
LEVEL0_VARIABLES = ("area", "w", "rt", "conc_calib")


def _concentrations(
    df: pd.DataFrame, df_flags: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The substances of the dataset that have a concentration, for a NAS file of
    concentrations; 400 if none has one."""
    substances = [s for s in df_flags.columns if (s, "conc") in df.columns]
    if not substances:
        raise HTTPException(
            status_code=400,
            detail="This dataset has no concentrations to export",
        )
    kept = ["-", *substances]
    columns = [column for column in df.columns if column[0] in kept]
    return df[columns], df_flags[substances]


def _check_end_times(df: pd.DataFrame, shown: int = 3) -> None:
    """400 if a point has no end time (a measurement at a single time, see the
    CSV import): a NAS file needs the start and end of every sample."""
    ends = df[("-", "datetime_end")]
    starts = df[("-", "datetime_start")][ends.isna()]
    if starts.empty:
        return
    times = ", ".join(f"{time:%Y-%m-%d %H:%M:%S}" for time in starts[:shown])
    raise HTTPException(
        status_code=400,
        detail=f"A NAS file needs an end time for every point: {len(starts)} "
        f"point(s) have none, starting at {times}{', ...' if len(starts) > shown else ''}. "
        "Import the data again with end times, or export it as CSV.",
    )


def _nas_data_type(nas: EbasNasaAmes, df: pd.DataFrame) -> NasDataType:
    """GC raw data (peak areas...) for a dataset of level 0 (from the metadata of
    the file it was imported from), or with peak areas... but no concentration;
    else concentrations, as for any other level."""
    if str(nas.metadata.get("datalevel") or "").startswith("0"):
        return NasDataType.GC_RAW
    variables = set(df.columns.get_level_values(1))
    if "conc" not in variables and variables.intersection(LEVEL0_VARIABLES):
        nas.metadata["datalevel"] = "0"
        return NasDataType.GC_RAW
    return NasDataType.GC_CONCS


def _generic_columns_for_csv(
    df: pd.DataFrame, df_flags: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The data and flags of a generic dataset as the CSV export writes them: a
    column per variable, written as a concentration is
    ("<substance>.<variable>-Value"), with the flags of its substance."""
    data = {}
    flags = {}
    for substance, variable in df.columns:
        if substance == "-":
            data[(substance, variable)] = df[(substance, variable)]
        elif variable != "flag":
            name = f"{substance}.{variable}"
            data[(name, "conc")] = df[(substance, variable)]
            flags[name] = df_flags[substance]
    return (
        pd.DataFrame(data, index=df.index),
        pd.DataFrame(flags, index=df_flags.index, dtype=object),
    )


@router.get("/ExportData/ExportCSV")
def export_csv(
    dataset: Dataset = Depends(_dataset_for_export), db: Session = Depends(get_db)
) -> StreamingResponse:
    # All the variables: the concentrations and e.g. the peak areas of level 0 data
    df, df_flags = read_dataset(db, dataset, for_export=True)
    if dataset.data_type == GENERIC_DATA_TYPE:
        df, df_flags = _generic_columns_for_csv(df, df_flags)

    csv = StringIO()

    lines = [
        "CSV data export from QATool for ACTRIS;",
        "",
        "Flags:;3-digit EBAS flag codes next to each other (e.g. 147559 = flags 147 and 559);000 = no flag;",
        "",
    ]
    add_comment_line = lambda line: f"# {line}\n"
    csv.write("".join(map(add_comment_line, lines)))

    export_EmpaQATool(
        df,
        out_filepath=csv,
        ebas_flags=df_flags,
        # The values flagged invalid are kept: importing the file again (or in
        # another QA tool instance) must not lose them. Only values that are
        # really missing are written as 9s.
        invalid_as_missing=False,
    )

    content = csv.getvalue().encode("utf-8")
    file_name = f"{dataset.station_code}_{dataset.start_date.strftime('%Y%m%d')}_{dataset.revision.strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        iter([content]),
        media_type="text/csv",
        headers=_download_headers(file_name),
    )


def nas_missing_metadata(db: Session, dataset: Dataset) -> list[str]:
    """Header fields a NAS file of the dataset needs that are not set."""
    persons = dataset_person_ids(db, dataset.id)
    institution = dataset_organization(db, dataset)
    global_keys = {
        key for substance, _, key, _ in get_dataset_metadata(db, dataset.id)
        if substance is None
    } | set(get_station_metadata(db, dataset.station_code))
    return missing_fields(
        global_keys,
        dataset.station_code,
        has_originator=bool(persons["originator"]),
        has_submitter=bool(persons["submitter"]),
        organization_lab_code=institution.lab_code if institution else None,
        has_organization=institution is not None,
    )


@router.get("/ExportData/NasMissingMetadata")
def nas_missing_metadata_endpoint(
    dataset: Dataset = Depends(_dataset_for_export), db: Session = Depends(get_db)
) -> JSONResponse:
    return JSONResponse({"missing": nas_missing_metadata(db, dataset)})


@router.get("/ExportData/ExportNASAAMES")
def export_nasa_ames(
    dataset: Dataset = Depends(_dataset_for_export), db: Session = Depends(get_db)
) -> StreamingResponse:
    generic = dataset.data_type == GENERIC_DATA_TYPE
    df, df_flags = read_dataset(db, dataset, for_export=True)
    if df.empty:
        raise HTTPException(status_code=400, detail="The dataset has no data to export")
    _check_end_times(df)
    if generic:
        variables = get_dataset_variables(db, dataset.id)
        try:
            check_generic_columns(df, variables)
        except ValueError as ex:
            raise HTTPException(status_code=400, detail=str(ex)) from ex

    nas = EbasNasaAmes()
    nas.metadata["station_code"] = dataset.station_code
    nas.metadata["startdate"] = dataset.start_date
    nas.metadata["revdate"] = dataset.revision

    station_rows = [
        (None, None, key, value)
        for key, value in get_station_metadata(db, dataset.station_code).items()
    ]
    metadata_rows = station_rows + get_dataset_metadata(db, dataset.id)
    try:
        # The global metadata first (only it applies without variables): the data
        # level, and the instrument type ebas-io checks level 0 variables against
        apply_metadata(nas, metadata_rows)
        # The column of the app of each NAS variable (None: gas chromatograph)
        columns = None
        if generic:
            # Written as they were read: the data level doesn't change
            try:
                columns = set_generic_dataframe(nas, df, df_flags, variables)
            except ValueError as ex:  # e.g. more than 5 flags on a point
                raise HTTPException(status_code=400, detail=str(ex)) from ex
        else:
            data_type = _nas_data_type(nas, df)
            if data_type != NasDataType.GC_RAW:
                df, df_flags = _concentrations(df, df_flags)
            set_nas_dataframe(
                nas,
                df.rename(columns={"conc": "C"}, level=1),
                ebas_flags=df_flags,
                data_type=data_type,
            )
        # Then the metadata of the variables
        apply_metadata(nas, metadata_rows, columns)
        apply_qa_blocks(
            nas, qa_blocks_as_values(get_qa_blocks(db, dataset.id)), columns
        )
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=f"Invalid metadata: {ex}") from ex

    def institution_of(institution_id: int | None) -> Institution | None:
        return db.get(Institution, institution_id) if institution_id else None

    for role, ids in dataset_person_ids(db, dataset.id).items():
        persons = [db.get(Person, person_id) for person_id in ids]
        nas.metadata[role] = [
            person_to_ebas(person, institution_of(person.institution_id))
            for person in persons
        ]
    organization = dataset_organization(db, dataset)
    if organization:
        nas.metadata["org"] = institution_to_ebas(organization)
        if not nas.metadata.get("lab_code"):
            nas.metadata["lab_code"] = organization.lab_code

    file_content = StringIO()
    nas.write(fileobj=file_content)
    content = file_content.getvalue().encode("utf-8")

    headers = _download_headers(nas.metadata.filename)
    return StreamingResponse(iter([content]), media_type="text/plain", headers=headers)
