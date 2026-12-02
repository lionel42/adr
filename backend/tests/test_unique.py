"""Duplicates the database refuses: one dataset per (station, start, revision),
one flag per (substance or all, dt_start, dt_end or point, flag). They guard
against two requests doing the same at the same moment (double click, two users)."""

from datetime import UTC, datetime

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, Text, inspect
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlmodel import Session, create_engine, select

from .. import dataset_storage
from ..db import add_dataset_unique_index
from ..models import DATASET_UNIQUE_INDEX, Dataset
from ..routers import imports, qatool
from .helpers import _import_test_csv

POINT = 1672534619  # 2023-01-01 00:56:59, a point of the test CSV


def _flag_table(dataset_id: int) -> Table:
    return dataset_storage._get_annotation_table(
        dataset_id, MetaData(), dataset_storage.DataType.FLAG
    )


def _insert_flag(session: Session, dataset_id: int, substance, dt_end, flag=147):
    session.execute(
        _flag_table(dataset_id).insert(),
        {
            "substance": substance,
            "dt_start": POINT,
            "dt_end": dt_end,
            "dt_created": datetime.now(UTC),
            "flag": flag,
        },
    )
    session.flush()


@pytest.mark.parametrize(
    ("substance", "dt_end"),
    [("ethane", None), (None, None), ("ethane", POINT + 600), (None, POINT + 600)],
    ids=["point", "point, all substances", "range", "range, all substances"],
)
def test_the_same_flag_cannot_be_stored_twice(
    admin_client: TestClient, session: Session, substance, dt_end
):
    dataset = _import_test_csv(admin_client, session)
    _insert_flag(session, dataset.id, substance, dt_end)

    with pytest.raises(IntegrityError):
        _insert_flag(session, dataset.id, substance, dt_end)
    session.rollback()


def test_different_flags_of_a_point_are_kept(admin_client: TestClient, session: Session):
    dataset = _import_test_csv(admin_client, session)
    _insert_flag(session, dataset.id, "ethane", None)
    _insert_flag(session, dataset.id, "ethane", None, flag=999)
    _insert_flag(session, dataset.id, None, None)  # all substances
    _insert_flag(session, dataset.id, "ethane", POINT)  # a range of one point
    _insert_flag(session, dataset.id, "ethene", None)


def test_upgrade_removes_duplicate_flags_and_adds_the_unique_index(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    engine = session.get_bind()
    name = f"flags_{dataset.id}"
    legacy = MetaData()
    table = Table(
        name,
        legacy,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("substance", String(128), nullable=True),
        Column("dt_start", Integer, nullable=False),
        Column("dt_end", Integer, nullable=True),
        Column("dt_created", DateTime, nullable=False),
        Column("created_by", String(255), nullable=True),
        Column("flag", Integer),
    )
    session.close()
    legacy.drop_all(engine)
    legacy.create_all(engine)
    row = {"dt_start": POINT, "dt_created": datetime(2024, 1, 1), "flag": 147}
    with engine.begin() as conn:
        conn.execute(
            table.insert(),
            [
                {**row, "substance": "ethane", "dt_end": None, "created_by": "first"},
                {**row, "substance": "ethane", "dt_end": None, "created_by": "again"},
                {**row, "substance": None, "dt_end": None, "created_by": "all"},
                {**row, "substance": None, "dt_end": None, "created_by": "all again"},
                {**row, "substance": "ethane", "dt_end": POINT + 600, "created_by": "range"},
            ],
        )

    dataset_storage.upgrade_dataset_tables(engine)
    dataset_storage.upgrade_dataset_tables(engine)  # nothing left to do

    flags = pd.read_sql_table(name, con=engine)
    assert sorted(flags["created_by"]) == ["all", "first", "range"]
    indexes = {index["name"] for index in inspect(engine).get_indexes(name)}
    assert f"uq_{name}_flag" in indexes


def test_the_same_dataset_cannot_be_stored_twice(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    session.add(
        Dataset(
            name="copy",
            station_code=dataset.station_code,
            start_date=dataset.start_date,
            revision=dataset.revision,
            creation_date=datetime.now(UTC),
        )
    )

    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def _legacy_dataset_engine(tmp_path, duplicate: bool):
    """A database whose dataset table predates the unique index."""
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    legacy = MetaData()
    table = Table(
        "dataset",
        legacy,
        Column("id", Integer, primary_key=True),
        Column("name", Text),
        Column("station_code", String(8)),
        Column("start_date", DateTime),
        Column("revision", DateTime),
        Column("creation_date", DateTime),
    )
    legacy.create_all(engine)
    row = {
        "station_code": "JFJ",
        "start_date": datetime(2023, 1, 1),
        "revision": datetime(2023, 2, 1),
        "creation_date": datetime(2023, 2, 1),
    }
    with engine.begin() as conn:
        conn.execute(table.insert(), [{**row, "name": "a"}])
        if duplicate:
            conn.execute(table.insert(), [{**row, "name": "b"}])
    return engine


def _dataset_indexes(engine) -> set[str]:
    return {index["name"] for index in inspect(engine).get_indexes("dataset")}


def test_startup_adds_the_dataset_unique_index(tmp_path):
    engine = _legacy_dataset_engine(tmp_path, duplicate=False)

    add_dataset_unique_index(engine)
    add_dataset_unique_index(engine)  # nothing left to do

    assert DATASET_UNIQUE_INDEX in _dataset_indexes(engine)


def test_startup_keeps_duplicate_datasets_and_warns(tmp_path, caplog):
    engine = _legacy_dataset_engine(tmp_path, duplicate=True)

    add_dataset_unique_index(engine)

    assert DATASET_UNIQUE_INDEX not in _dataset_indexes(engine)
    assert "Datasets 1,2 are the same" in caplog.text


def _raise_integrity_error(*args, **kwargs):
    raise IntegrityError("INSERT ...", {}, Exception("UNIQUE constraint failed"))


def _import_one_point(admin_client: TestClient, flag: str = "000"):
    return admin_client.post(
        "/Import/ImportCSV",
        files={
            "csvFile": (
                "TEST_20200101_20200102.csv",
                "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag\n"
                f"2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;{flag}\n",
                "text/csv",
            )
        },
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    )


def _with_rows_twice(function):
    """function, given its DataFrame of rows twice: the second copy collides
    with the first, as rows another import added at the same moment would."""

    def doubled(db, target, df):
        return function(db, target, pd.concat([df, df], ignore_index=True))

    return doubled


@pytest.mark.parametrize(
    ("function", "flag"),
    [("_upsert_data_rows", "000"), ("_insert_missing_flags", "147")],
)
def test_concurrent_import_answers_409_without_sql(
    admin_client: TestClient, session: Session, monkeypatch, function, flag
):
    # The real insert fails on the unique key (pandas' to_sql would wrap the
    # IntegrityError in its own DatabaseError, answered 500)
    monkeypatch.setattr(
        dataset_storage, function, _with_rows_twice(getattr(dataset_storage, function))
    )

    response = _import_one_point(admin_client, flag)

    assert response.status_code == 409
    assert response.json()["message"] == imports.CONCURRENT_IMPORT_MESSAGE
    # The failed import left nothing behind
    assert session.exec(select(Dataset)).all() == []


def test_concurrent_flagging_answers_409(
    admin_client: TestClient, session: Session, monkeypatch
):
    dataset = _import_test_csv(admin_client, session)
    monkeypatch.setattr(qatool, "flag_points", _raise_integrity_error)

    response = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": f"20230101005659_ethane_{dataset.id}", "flag": 147},
    )

    assert response.status_code == 409
    assert response.json()["success"] is False
    assert "same moment" in response.json()["message"]


@pytest.mark.parametrize("code", [1205, 1213])
def test_flagging_that_gets_no_row_lock_answers_409(
    admin_client: TestClient, session: Session, monkeypatch, code
):
    """MySQL lock wait timeout, or deadlock (the request was undone): try again."""
    dataset = _import_test_csv(admin_client, session)

    def no_lock(*args, **kwargs):
        raise OperationalError("UPDATE ...", {}, Exception(code, "lock"))

    monkeypatch.setattr(qatool, "flag_points", no_lock)

    response = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": f"20230101005659_ethane_{dataset.id}", "flag": 147},
    )

    assert response.status_code == 409
    assert "try again" in response.json()["message"]


def test_other_database_errors_are_not_conflicts(
    admin_client: TestClient, session: Session, monkeypatch
):
    dataset = _import_test_csv(admin_client, session)

    def gone(*args, **kwargs):
        raise OperationalError("UPDATE ...", {}, Exception(2006, "MySQL server has gone away"))

    monkeypatch.setattr(qatool, "flag_points", gone)

    with pytest.raises(OperationalError):
        admin_client.post(
            "/QATool/SetFlagsOnPoints",
            data={"pointIds": f"20230101005659_ethane_{dataset.id}", "flag": 147},
        )
