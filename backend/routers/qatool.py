import json
import logging
import math
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import JSONResponse, Response
from sqlalchemy import desc, inspect, text
from sqlmodel import MetaData, Session, select

from ..auth.permissions import (
    PERM_DELETE,
    PERM_FLAG,
    PERM_QA,
    PERMISSIONS,
    CurrentUser,
)
from ..dataset_storage import (
    COMMENT_MAX_LENGTH,
    DATETIME_END_COL,
    DATETIME_START_COL,
    DEFAULT_VARIABLE,
    VARIABLE_LABELS,
    DataType,
    PointId,
    _flatten_column,
    _get_annotation_table,
    build_annotation_id,
    build_point_ids,
    datetime_to_epoch_seconds,
    find_matching_flag,
    flag_points,
    get_annotations,
    get_dataset_variables,
    get_station_metadata,
    list_dataset_substances,
    list_dataset_variables,
    parse_annotation_id,
    quote_identifier,
)
from ..db import get_db
from ..ebas_masterdata import footprint_station_code
from ..generic_nas import means_missing, variable_label
from ..models import (
    GENERIC_DATA_TYPE,
    INSTRUMENT_SUBSTANCE,
    Dataset,
    DatasetMetadata,
)
from ..quickstart import load_quickstart_entries
from ..web import (
    _dataset_access_allowed,
    _ensure_dataset_access,
    _ensure_unlocked,
    _json_response,
    _normalize_datetime,
    _parse_dataset_id,
    api_user,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _serialize_dataset(dataset: Dataset) -> dict[str, Any]:
    return {
        "id": dataset.id,
        "name": dataset.name,
        "station": dataset.station_code,
        "stationCode": dataset.station_code,
        "revision": (
            _normalize_datetime(dataset.revision).isoformat()
            if dataset.revision
            else None
        ),
        "startDate": (
            _normalize_datetime(dataset.start_date).isoformat()
            if dataset.start_date
            else None
        ),
        "creationDate": (
            _normalize_datetime(dataset.creation_date).isoformat()
            if dataset.creation_date
            else None
        ),
        "locked": dataset.locked,
    }


def _get_dataframe_for_substance(
    db: Session,
    dataset: Dataset,
    substance: str,
    variable: str = DEFAULT_VARIABLE,
    at: datetime | None = None,
) -> pd.DataFrame:
    """The start/end times and `variable` of a substance, sorted by time (only the
    point starting at `at`, if given).

    With the concentration, also its uncertainties (u_precision, u_expanded) when
    the dataset has them. Raises 404 if the substance has no such variable.
    """
    if variable not in list_dataset_variables(db, dataset).get(substance, []):
        raise HTTPException(
            status_code=404,
            detail=f"The dataset has no {variable} for {substance}",
        )

    table = dataset.table_name
    desired_columns = [
        ("-", DATETIME_START_COL),
        ("-", DATETIME_END_COL),
        (substance, variable),
    ]
    if variable == DEFAULT_VARIABLE:
        desired_columns += [(substance, "u_precision"), (substance, "u_expanded")]
    flat_names = {col: _flatten_column(col) for col in desired_columns}

    existing_col_names: set[str] = {
        col["name"] for col in inspect(db.connection()).get_columns(table)
    }
    columns = [col for col in desired_columns if flat_names[col] in existing_col_names]

    select_list = ", ".join(quote_identifier(db, flat_names[col]) for col in columns)

    start = quote_identifier(db, DATETIME_START_COL)
    where = f"WHERE {start} = :at " if at is not None else ""
    df = pd.read_sql(
        # Sorted by time: _collect_annotations relies on it
        sql=text(
            f"SELECT {select_list} FROM {quote_identifier(db, table)} "
            f"{where}ORDER BY {start}"
        ),
        con=db.connection(),
        params={"at": datetime_to_epoch_seconds(at)} if at is not None else None,
    )

    df.columns = pd.MultiIndex.from_tuples(columns)

    for dt_column in [("-", DATETIME_START_COL), ("-", DATETIME_END_COL)]:
        if dt_column in df.columns:
            df[dt_column] = pd.to_datetime(df[dt_column], unit="s")

    return df


def _collect_annotations(
    dt: pd.Index,
    df_annotations: pd.DataFrame,
    dataset_id: int,
    value_col: Literal["flag", "comment"],
    id_key: Literal["flagId", "commentId"],
    value_key: Literal["value", "text"],
    can_delete: Callable[[str | None], bool] | None = None,
) -> list[list[dict[str, Any]]]:
    """Collect every annotation matching each timestamp in `dt`, as a list per point.

    Unlike a single scalar value, a point can have any number of flags/comments,
    so the result is a list of records (one list per entry in `dt`, in order).
    `dt` must be sorted. With `can_delete` (called with the author), each record
    says whether the user can delete it (`canDelete`).
    """
    if dt.has_duplicates:
        duplicate_datetimes = dt[dt.duplicated()].unique()
        raise ValueError(f"Data contains duplicate timestamp(s): {duplicate_datetimes}")
    if not dt.is_monotonic_increasing:
        raise ValueError("Data timestamps must be sorted")

    result: list[list[dict[str, Any]]] = [[] for _ in range(len(dt))]
    if df_annotations.empty:
        return result

    def _record(row) -> dict[str, Any]:
        value = getattr(row, value_col)
        created_at = row.dt_created
        created_by = None if pd.isna(row.created_by) else row.created_by
        record = {
            id_key: build_annotation_id(int(row.id), dataset_id),
            value_key: None if pd.isna(value) else value,
            "createdBy": created_by,
            "createdAt": None if pd.isna(created_at) else created_at.isoformat(),
        }
        if can_delete is not None:
            record["canDelete"] = can_delete(created_by)
        return record

    mask_single = df_annotations["dt_end"].isna()
    df_single_annotations = df_annotations.loc[mask_single]
    df_range_annotations = df_annotations.loc[~mask_single]

    # Ranges: binary search on the sorted times
    dt_values = dt.to_numpy()
    for row in df_range_annotations.itertuples(index=False):
        first = np.searchsorted(dt_values, row.dt_start.to_datetime64(), side="left")
        last = np.searchsorted(dt_values, row.dt_end.to_datetime64(), side="right")
        record = _record(row)
        for idx in range(first, last):
            result[idx].append(record)

    if not df_single_annotations.empty:
        position_of = {timestamp: i for i, timestamp in enumerate(dt)}
        missing = []
        for row in df_single_annotations.itertuples(index=False):
            if row.dt_start in position_of:
                result[position_of[row.dt_start]].append(_record(row))
            else:
                missing.append(row.dt_start)
        # Such an annotation stays in the database, but can't be shown
        if missing:
            logger.warning(
                "Dataset %s: %s %s(s) without a data point, not shown: %s",
                dataset_id,
                len(missing),
                value_col,
                ", ".join(str(t) for t in missing[:10]),
            )

    return result


def _build_flags_for_points(
    dt: pd.Index, df_flags: pd.DataFrame, dataset: Dataset, user: CurrentUser
) -> list[list[dict[str, Any]]]:
    return _collect_annotations(
        dt,
        df_flags,
        dataset.id,
        "flag",
        "flagId",
        "value",
        lambda created_by: _can_delete_annotation(user, dataset, created_by, "flag"),
    )


def _build_comments_for_points(
    dt: pd.Index, df_comments: pd.DataFrame, dataset: Dataset, user: CurrentUser
) -> list[list[dict[str, Any]]]:
    return _collect_annotations(
        dt,
        df_comments,
        dataset.id,
        "comment",
        "commentId",
        "text",
        lambda created_by: _can_delete_annotation(user, dataset, created_by, "comment"),
    )


# Decimal places of the values sent to the plots: enough for the units used
# (e.g. pmol/mol), and fewer digits make smaller responses (after gzip, 0.8 MB
# instead of 1.4 MB at the default of 10 for 50 000 points). A value in much
# smaller units (below 0.00005) would be sent as 0.
POINTS_DECIMALS = 4


def _points_json(points: pd.DataFrame) -> str:
    return points.to_json(orient="records", double_precision=POINTS_DECIMALS)


def _build_points_for_substance(
    db: Session,
    dataset: Dataset,
    user: CurrentUser,
    substance: str,
    variable: str = DEFAULT_VARIABLE,
    at: datetime | None = None,
) -> pd.DataFrame:
    """The points of a substance (only the one starting at `at`, if given): `value`
    is its `variable`; precision and accuracy are only set for the concentration.
    Each flag and comment says whether `user` can delete it (`canDelete`)."""
    df = _get_dataframe_for_substance(db, dataset, substance, variable, at)

    dt_start_col = df[("-", DATETIME_START_COL)]

    df_flags, df_comments = (
        get_annotations(db, dataset.id, substance=substance, data_type=kind, at=at)
        for kind in (DataType.FLAG, DataType.COMMENT)
    )

    time_format = "%Y-%m-%dT%H:%M:%SZ"

    col_or_none = lambda col: df[col] if col in df.columns else None
    # Uncertainties accompany concentrations only
    uncertainty = lambda name: (
        col_or_none((substance, name)) if variable == DEFAULT_VARIABLE else None
    )
    df = pd.DataFrame(
        {
            "id": build_point_ids(dataset.id, substance, dt_start_col),
            "startTime": dt_start_col.dt.strftime(time_format),
            "endTime": df[("-", DATETIME_END_COL)].dt.strftime(time_format),
            "value": col_or_none((substance, variable)),
            "substance": substance,
            "flags": _build_flags_for_points(
                pd.Index(dt_start_col.values), df_flags, dataset, user
            ),
            "precision": uncertainty("u_precision"),
            "accuracy": uncertainty("u_expanded"),
            "comments": _build_comments_for_points(
                pd.Index(dt_start_col.values), df_comments, dataset, user
            ),
        }
    )

    return df


def _get_dataset_for_reading(
    db: Session, user: CurrentUser, dataset_id: int
) -> Dataset:
    """Load a dataset, raising 404 if missing and 403 without QA rights on its station."""
    dataset = db.get(Dataset, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    _ensure_dataset_access(user, dataset, PERM_QA)
    return dataset


@router.get("/QATool/GetDatasets")
def get_datasets(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:

    datasets = db.scalars(select(Dataset)).all()

    output: list[dict[str, Any]] = []
    for dataset in datasets:
        if _dataset_access_allowed(user, dataset, PERM_QA):
            output.append(_serialize_dataset(dataset))

    output.sort(
        key=lambda item: (
            item["station"] or "",
            item["startDate"] or "",
            item["revision"] or "",
        ),
        reverse=False,
    )
    return JSONResponse(output)


@router.get("/QATool/GetDatasetsForStation")
def get_datasets_for_station(
    station_code: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    if not user.can(PERM_QA, station_code.strip()):
        raise HTTPException(status_code=403, detail="Access denied")
    datasets = _load_datasets_for_station(db, station_code)

    output: list[dict[str, Any]] = []
    for dataset in datasets:
        output.append(_serialize_dataset(dataset))

    return JSONResponse(output)


@router.get("/QATool/GetDatasetInfo")
def get_dataset_info(
    dataset_id: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    dataset = _get_dataset_for_reading(db, user, _parse_dataset_id(dataset_id))

    metadata_rows = db.scalars(
        select(DatasetMetadata).where(DatasetMetadata.dataset_id == dataset.id)
    ).all()

    payload = _serialize_dataset(dataset)
    payload["metadata"] = [
        {"key": row.key, "value": row.value} for row in metadata_rows
    ]
    # The user's rights on the dataset's station
    payload["rights"] = [
        permission
        for permission in PERMISSIONS
        if user.can(permission, dataset.station_code)
    ]
    return JSONResponse(payload)


@router.get("/QATool/GetSubstancesForDataset")
def get_substances_for_dataset(
    dataset_id: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    dataset = _get_dataset_for_reading(db, user, _parse_dataset_id(dataset_id))
    substances = list_dataset_substances(db, dataset)
    return JSONResponse(substances)


@router.get("/QATool/GetVariablesForDataset")
def get_variables_for_dataset(
    dataset_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    """The variables each substance of a dataset can be plotted with, in order
    (concentration first): {substance: [{name, label}]}."""
    dataset = _get_dataset_for_reading(db, user, dataset_id)
    labels = {}
    if dataset.data_type == GENERIC_DATA_TYPE:
        labels = {
            (variable.substance, variable.variable): variable_label(
                variable, VARIABLE_LABELS
            )
            for variable in get_dataset_variables(db, dataset.id)
        }
    return JSONResponse(
        {
            substance: [
                {
                    "name": name,
                    "label": labels.get((substance, name))
                    or VARIABLE_LABELS.get(name, name),
                }
                for name in names
            ]
            for substance, names in list_dataset_variables(db, dataset).items()
        }
    )


def _flag_substance(dataset: Dataset, substance: str | None, flag: int) -> str | None:
    """The substance a flag set on `substance` is stored for: None (the whole
    row) for the instrument variables of a generic dataset, but for the flags
    meaning missing (a missing pressure doesn't make the row missing), see
    generic_nas."""
    if (
        dataset.data_type == GENERIC_DATA_TYPE
        and substance == INSTRUMENT_SUBSTANCE
        and not means_missing(flag)
    ):
        return None
    return substance


def _default_variable(db: Session, dataset: Dataset, substance: str) -> str | None:
    """The variable plotted when none is given: the concentration, else the
    substance's first variable (e.g. the main quantity of a wavelength of a
    generic dataset, see VARIABLE_LABELS). None if the substance has no
    variable."""
    variables = list_dataset_variables(db, dataset).get(substance, [])
    if not variables:
        return None
    return DEFAULT_VARIABLE if DEFAULT_VARIABLE in variables else variables[0]


@router.get("/QATool/GetTimeSeriesData")
def get_time_series_data(
    dataset_id: int,
    substance: str,
    variable: str | None = None,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> Response:
    """The points of a substance: its `variable`, by default its concentration,
    else its first variable."""
    dataset = _get_dataset_for_reading(db, user, dataset_id)
    if variable is None:
        variable = _default_variable(db, dataset, substance) or DEFAULT_VARIABLE
    points = _build_points_for_substance(db, dataset, user, substance, variable)
    return Response(_points_json(points), media_type="application/json")


@router.post("/QATool/SaveComment")
def save_comment(
    pointId: str = Form(...),
    comment: str = Form(default="", max_length=COMMENT_MAX_LENGTH),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    try:
        point = PointId.parse(pointId)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))

    if not comment.strip():
        raise HTTPException(status_code=400, detail="The comment is empty")

    dataset = _get_dataset_for_reading(db, user, point.dataset_id)
    _ensure_unlocked(db, dataset)
    _ensure_substances_in_dataset(db, dataset, [point.substance])

    metadata = MetaData()
    comment_table = _get_annotation_table(
        point.dataset_id, metadata, DataType.COMMENT
    )
    now = datetime.now(UTC)

    data = {
        "substance": point.substance,
        "dt_start": datetime_to_epoch_seconds(point.dt),
        "dt_end": None,
        "dt_created": now,
        "comment": comment,
        "created_by": user.username,
    }

    result = db.execute(comment_table.insert().values(**data))

    db.commit()

    return JSONResponse(
        {
            "success": True,
            "message": "Comment saved",
            "commentId": build_annotation_id(
                result.inserted_primary_key[0], point.dataset_id
            ),
        }
    )


def _ensure_substances_in_dataset(
    db: Session, dataset: Dataset, substances: list[str]
) -> None:
    """400 if a substance isn't in the dataset: its annotations would never be shown."""
    unknown = sorted(set(substances) - set(list_dataset_variables(db, dataset)))
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"The dataset has no substance {', '.join(unknown)}",
        )


def _validate_flag_value(flag: int) -> int:
    flag = int(flag)
    if flag > 999:
        raise ValueError("Flag value must be less than or equal to 999")
    if flag < 0:
        raise ValueError("Flag value must be greater than or equal to 0")
    if flag == 0:
        # 000 (valid) is the absence of flags: it would be stored and change nothing
        raise ValueError("000 (valid) is not a flag: to make a point valid, remove its flags")
    return flag


@router.post("/QATool/SetFlagsOnPoints")
def set_flags_on_points(
    pointIds: str = Form(...),
    flag: int = Form(...),
    comment: str = Form(default="", max_length=COMMENT_MAX_LENGTH),
    flagAllSubstances: bool = Form(default=False),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_FLAG)),
) -> JSONResponse:

    try:
        flag = _validate_flag_value(flag)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))

    try:
        points = [
            PointId.parse(item.strip()) for item in pointIds.split(";") if item.strip()
        ]
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))
    if not points:
        raise HTTPException(status_code=400, detail="No points selected")

    points_of_dataset: dict[int, list[PointId]] = defaultdict(list)
    for point in points:
        points_of_dataset[point.dataset_id].append(point)

    datasets = db.scalars(
        select(Dataset).where(Dataset.id.in_(points_of_dataset.keys()))
    ).all()
    if len(datasets) != len(points_of_dataset) or not all(
        _dataset_access_allowed(user, dataset, PERM_FLAG) for dataset in datasets
    ):
        raise HTTPException(
            status_code=403,
            detail="You can't set flags on these points: their dataset was deleted, "
            "or you don't have the Flag right on its station",
        )

    _ensure_unlocked(db, *datasets)
    if not flagAllSubstances:
        for dataset in datasets:
            _ensure_substances_in_dataset(
                db,
                dataset,
                [point.substance for point in points_of_dataset[dataset.id]],
            )

    now = datetime.now(UTC)
    flag_ids: list[str] = []
    dataset_of_id = {dataset.id: dataset for dataset in datasets}
    for dataset_id, dataset_points in points_of_dataset.items():
        targets = [
            (
                None
                if flagAllSubstances
                else _flag_substance(dataset_of_id[dataset_id], point.substance, flag),
                datetime_to_epoch_seconds(point.dt),
            )
            for point in dataset_points
        ]
        ids = flag_points(
            db, dataset_id, targets, flag, comment, user.username, created_at=now
        )
        flag_ids.extend(build_annotation_id(row_id, dataset_id) for row_id in ids)

    db.commit()
    return JSONResponse(
        {
            "success": True,
            "message": "Flags set",
            "flagIds": flag_ids,
        }
    )


@router.post("/QATool/SetFlagsOnDateRange")
def set_flags_on_date_range(
    dataset_id: str = Form(...),
    substance: str = Form(...),
    allSubstances: bool = Form(...),
    flag: int = Form(...),
    start: datetime = Form(...),
    end: datetime = Form(...),
    comment: str = Form(default="", max_length=COMMENT_MAX_LENGTH),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_FLAG)),
) -> JSONResponse:
    dataset_id = _parse_dataset_id(dataset_id)

    try:
        flag = _validate_flag_value(flag)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))

    dataset = db.scalar(select(Dataset).where(Dataset.id == dataset_id))
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    _ensure_dataset_access(
        user,
        dataset,
        PERM_FLAG,
        error_detail="You don't have the right to set flags on this dataset",
    )

    _ensure_unlocked(db, dataset)
    if not allSubstances:
        _ensure_substances_in_dataset(db, dataset, [substance])

    start_utc = _normalize_datetime(start) or start
    end_utc = _normalize_datetime(end) or end
    if end_utc <= start_utc:
        raise HTTPException(
            status_code=400, detail="The end must be after the start (it is excluded)"
        )
    row_substance = (
        None if allSubstances else _flag_substance(dataset, substance, flag)
    )

    metadata = MetaData()
    flag_table = _get_annotation_table(dataset_id, metadata, DataType.FLAG)
    comment_table = _get_annotation_table(dataset_id, metadata, DataType.COMMENT)
    now = datetime.now(UTC)
    dt_start = datetime_to_epoch_seconds(start_utc)
    # The end is excluded; stored flags include their end (see point_ebas_flags),
    # and the times are whole seconds
    dt_end = math.ceil(end_utc.timestamp()) - 1

    existing_flag_id = find_matching_flag(
        db, dataset_id, row_substance, dt_start, dt_end, flag
    )
    if existing_flag_id is not None:
        flag_id = build_annotation_id(existing_flag_id, dataset_id)
    else:
        result = db.execute(
            flag_table.insert().values(
                substance=row_substance,
                dt_start=dt_start,
                dt_end=dt_end,
                dt_created=now,
                flag=flag,
                created_by=user.username,
            )
        )
        flag_id = build_annotation_id(result.inserted_primary_key[0], dataset_id)

    comment_id = None
    if comment:
        result_comment = db.execute(
            comment_table.insert().values(
                substance=row_substance,
                dt_start=dt_start,
                dt_end=dt_end,
                dt_created=now,
                comment=comment,
                created_by=user.username,
            )
        )
        comment_id = build_annotation_id(
            result_comment.inserted_primary_key[0], dataset_id
        )

    db.commit()
    return JSONResponse(
        {
            "success": True,
            "message": "Flags set",
            "flagId": flag_id,
            "commentId": comment_id,
        }
    )


@router.get("/QATool/GetPoint")
def get_point(
    pointId: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:
    try:
        point = PointId.parse(pointId)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))

    dataset = _get_dataset_for_reading(db, user, point.dataset_id)

    # The same point as in GetTimeSeriesData. Point ids don't say which variable
    # was plotted: the concentration, else the substance's first variable.
    variable = _default_variable(db, dataset, point.substance)
    if variable is None:
        raise HTTPException(status_code=404, detail="Point not found")
    points = _build_points_for_substance(
        db, dataset, user, point.substance, variable, at=point.dt
    )
    if points.empty:
        raise HTTPException(status_code=404, detail="Point not found")
    payload = json.loads(_points_json(points))[0]

    payload["dataset"] = _serialize_dataset(dataset)
    # The footprint images are named by the EBAS station code, found from the
    # station code or its GAW id (both shown to the user)
    gaw_id = get_station_metadata(db, dataset.station_code).get("station_gaw_id") or None
    payload["stationGawId"] = gaw_id
    payload["footprintStation"] = footprint_station_code(dataset.station_code, gaw_id)
    return JSONResponse(payload)


def _delete_annotation_refusal(
    user: CurrentUser, dataset: Dataset, created_by: str | None, kind: str
) -> str | None:
    """Why the user can't delete a flag or comment by `created_by`, or None if they
    can. On the dataset's station: anyone's with the delete right; own flags with
    the flag right; own comments with the QA right (needed to add them)."""
    if _dataset_access_allowed(user, dataset, PERM_DELETE):
        return None
    own_right = PERM_FLAG if kind == "flag" else PERM_QA
    if not _dataset_access_allowed(user, dataset, own_right):
        return f"You don't have the right to delete {kind}s on this dataset"
    if created_by != user.username:
        return f"You can only delete your own {kind}s on this dataset"
    return None


def _can_delete_annotation(
    user: CurrentUser, dataset: Dataset, created_by: str | None, kind: str
) -> bool:
    """Whether the delete endpoints would accept it (also not on a locked dataset)."""
    return not dataset.locked and (
        _delete_annotation_refusal(user, dataset, created_by, kind) is None
    )


def _ensure_can_delete_annotation(
    user: CurrentUser, dataset: Dataset, created_by: str | None, kind: str
) -> None:
    refusal = _delete_annotation_refusal(user, dataset, created_by, kind)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)


@router.delete("/QATool/DeleteFlag")
def delete_flag(
    flagId: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user()),
) -> JSONResponse:
    try:
        row_id, dataset_id = parse_annotation_id(flagId)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))

    # 403 without access to the station before saying whether the flag exists
    dataset = _get_dataset_for_reading(db, user, dataset_id)

    metadata = MetaData()
    flag_table = _get_annotation_table(dataset_id, metadata, DataType.FLAG)

    row = (
        db.execute(select(flag_table).where(flag_table.c.id == row_id))
        .mappings()
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Flag not found")

    _ensure_can_delete_annotation(user, dataset, row["created_by"], "flag")
    _ensure_unlocked(db, dataset)

    db.execute(flag_table.delete().where(flag_table.c.id == row_id))

    # Record the removal as a comment on the same point, so it stays in the audit trail.
    comment_table = _get_annotation_table(dataset_id, metadata, DataType.COMMENT)
    now = datetime.now(UTC)
    db.execute(
        comment_table.insert().values(
            substance=row["substance"],
            dt_start=row["dt_start"],
            dt_end=row["dt_end"],
            dt_created=now,
            comment=f"Flag {row['flag']} removed ",
            created_by=user.username,
        )
    )

    db.commit()
    return _json_response("Flag deleted")


@router.delete("/QATool/DeleteComment")
def delete_comment(
    commentId: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user()),
) -> JSONResponse:
    try:
        row_id, dataset_id = parse_annotation_id(commentId)
    except ValueError as ex:
        raise HTTPException(status_code=400, detail=str(ex))

    # 403 without access to the station before saying whether the comment exists
    dataset = _get_dataset_for_reading(db, user, dataset_id)

    metadata = MetaData()
    comment_table = _get_annotation_table(dataset_id, metadata, DataType.COMMENT)

    row = (
        db.execute(select(comment_table).where(comment_table.c.id == row_id))
        .mappings()
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Comment not found")

    _ensure_can_delete_annotation(user, dataset, row["created_by"], "comment")
    _ensure_unlocked(db, dataset)

    db.execute(comment_table.delete().where(comment_table.c.id == row_id))
    db.commit()

    # Comments leave no trace in the data: keep one in the server log. Texts as
    # repr: a line break in them can't make a line that looks like another entry.
    logger.info(
        "Comment deleted by %r: dataset %s, substance %r, dt_start %s, dt_end %s, "
        "created by %r at %s, text %r",
        user.username,
        dataset_id,
        row["substance"],
        row["dt_start"],
        row["dt_end"],
        row["created_by"],
        row["dt_created"],
        row["comment"],
    )
    return _json_response("Comment deleted")


@router.get("/QuickStart/GetQuickStartEntries")
def get_quickstart_entries(
    dataset_id: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(api_user(PERM_QA)),
) -> JSONResponse:

    dataset = _get_dataset_for_reading(db, user, _parse_dataset_id(dataset_id))
    entries = load_quickstart_entries(db)
    # Substance names are case-sensitive (see SUBSTANCE_NAME_TYPE)
    substances = set(list_dataset_substances(db, dataset))

    available = [
        entry
        for entry in entries
        if entry["substance1"] in substances and entry["substance2"] in substances
    ]
    return JSONResponse(available)


def _load_datasets_for_station(db: Session, station_code: str) -> list[Dataset]:
    requested_station_code = station_code.strip()
    if not requested_station_code:
        raise HTTPException(status_code=400, detail="station_code is required")

    return db.scalars(
        select(Dataset)
        .where(Dataset.station_code == requested_station_code)
        .order_by(desc(Dataset.start_date), desc(Dataset.revision))
    ).all()
