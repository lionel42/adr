from datetime import datetime
from types import SimpleNamespace

import pandas as pd
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, Float, inspect
from sqlalchemy.dialects.mysql.base import MySQLDialect
from sqlmodel import Session, select

from .. import dataset_storage
from ..models import Dataset
from .helpers import _import_test_csv


def _annotation_indexes(session: Session, table: str) -> list[tuple[str, list[str]]]:
    return sorted(
        (index["name"], index["column_names"])
        for index in inspect(session.get_bind()).get_indexes(table)
    )


def _expected_indexes(kind: str, table: str) -> list[tuple[str, list[str]]]:
    """The lookup index; for flags also the unique index (one flag per key)."""
    expected = [(f"ix_{table}_lookup", ["substance", "dt_start", "dt_end"])]
    if kind == "flags":
        expected.append(
            (f"uq_{table}_flag", ["substance_key", "dt_start", "dt_end_key", "flag"])
        )
    return sorted(expected)


def test_new_annotation_tables_have_lookup_index(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    for kind in ("flags", "comments"):
        table = f"{kind}_{dataset.id}"
        assert _annotation_indexes(session, table) == _expected_indexes(kind, table)


def test_requests_do_not_change_the_schema(
    admin_client: TestClient, session: Session, monkeypatch
):
    """Tables are created with the dataset (and upgraded at startup), not per request."""
    dataset = _import_test_csv(admin_client, session)

    def no_ddl(*args, **kwargs):
        raise AssertionError("schema changed during a request")

    monkeypatch.setattr(dataset_storage.MetaData, "create_all", no_ddl)
    monkeypatch.setattr(dataset_storage.Index, "create", no_ddl)

    point_id = f"20230101005659_ethane_{dataset.id}"
    responses = [
        admin_client.get(
            "/QATool/GetTimeSeriesData",
            params={"dataset_id": dataset.id, "substance": "ethane"},
        ),
        admin_client.get("/QATool/GetPoint", params={"pointId": point_id}),
        admin_client.post(
            "/QATool/SetFlagsOnPoints", data={"pointIds": point_id, "flag": 147}
        ),
        admin_client.post(
            "/QATool/SaveComment", data={"pointId": point_id, "comment": "hi"}
        ),
        admin_client.get("/ExportData/ExportCSV", params={"dataset_id": dataset.id}),
    ]
    for response in responses:
        assert response.status_code == 200, response.text


def test_upgrade_tables_from_older_versions(admin_client: TestClient, session: Session):
    dataset = _import_test_csv(admin_client, session)
    engine = session.get_bind()

    # Recreate the flags/comments tables as older versions of the app did:
    # 32-bit timestamps, no created_by, index named after the substance column
    from sqlalchemy import Column, DateTime, Index, Integer, MetaData, String, Table, Text

    legacy = MetaData()
    for kind, value_col in (("flags", Column("flag", Integer)), ("comments", Column("comment", Text))):
        table = Table(
            f"{kind}_{dataset.id}",
            legacy,
            Column("id", Integer, primary_key=True, autoincrement=True),
            Column("substance", String(128), nullable=True),
            Column("dt_start", Integer, nullable=False),
            Column("dt_end", Integer, nullable=True),
            Column("dt_created", DateTime, nullable=False),
            value_col,
        )
        Index(table.c.substance, table.c.dt_start, table.c.dt_end, table.c.dt_created)
    session.close()
    legacy.drop_all(engine)
    legacy.create_all(engine)
    with engine.begin() as conn:
        conn.execute(
            legacy.tables[f"flags_{dataset.id}"].insert(),
            {"substance": "ethane", "dt_start": 1672534619, "dt_created": datetime(2024, 1, 1), "flag": 147},
        )
    assert _annotation_indexes(session, f"flags_{dataset.id}") == [
        (f"flags_{dataset.id}.substance", ["dt_start", "dt_end", "dt_created"])
    ]

    # Running it again (next startup) changes nothing
    dataset_storage.upgrade_dataset_tables(engine)
    dataset_storage.upgrade_dataset_tables(engine)

    for kind in ("flags", "comments"):
        table = f"{kind}_{dataset.id}"
        assert _annotation_indexes(session, table) == _expected_indexes(kind, table)
    flags = pd.read_sql_table(f"flags_{dataset.id}", con=engine)
    assert flags["created_by"].tolist() == ["admin"]

    # Timestamps after 2038 fit
    after_2038 = 2**31 + 3600
    with engine.begin() as conn:
        conn.execute(
            dataset_storage._get_annotation_table(
                dataset.id, dataset_storage.MetaData(), dataset_storage.DataType.FLAG
            ).insert(),
            {"substance": "ethane", "dt_start": after_2038, "dt_created": datetime(2024, 1, 1), "flag": 999},
        )
    flags = pd.read_sql_table(f"flags_{dataset.id}", con=engine)
    assert after_2038 in flags["dt_start"].tolist()

    # The app still works with the upgraded tables
    point_id = f"20230101005659_ethane_{dataset.id}"
    response = admin_client.post(
        "/QATool/SetFlagsOnPoints", data={"pointIds": point_id, "flag": 559}
    ).json()
    assert response["success"] is True, response


def test_whole_number_columns_are_double(admin_client: TestClient, session: Session):
    """A first file with only whole numbers must not create integer columns
    (MySQL would round the decimals of later files)."""
    header = "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag"
    for precision in ("5", "5.37"):
        response = admin_client.post(
            "/Import/ImportCSV",
            files={
                "csvFile": (
                    "TEST_20200101_20200102.csv",
                    f"{header}\n2023-01-01 00:00:00;2023-01-01 00:30:00;2;1;{precision};\n",
                    "text/csv",
                )
            },
            data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
        ).json()
        assert response["success"] is True, response

    table = f"dataset_{session.exec(select(Dataset.id)).one()}"
    types = {
        col["name"]: col["type"]
        for col in inspect(session.get_bind()).get_columns(table)
    }
    for name, column_type in types.items():
        if name not in ("dt_start", "dt_end"):
            assert isinstance(column_type, Float), (name, column_type)
    values = pd.read_sql_table(table, con=session.get_bind())
    assert values["ethane.u_precision"].tolist() == [5.37]


class _FakeMySQLConnection:
    """Records the statements of `_upgrade_data_table` (no MySQL in the tests)."""

    class dialect:
        name = "mysql"
        identifier_preparer = MySQLDialect().identifier_preparer

    def __init__(self):
        self.statements = []

    def execute(self, statement):
        self.statements.append(str(statement))


def test_upgrade_turns_bigint_data_columns_into_double(monkeypatch):
    columns = [
        {"name": "dt_start", "type": BigInteger()},
        {"name": "dt_end", "type": BigInteger()},
        {"name": "ethane.conc", "type": Float()},
        {"name": "ethane.u_precision", "type": BigInteger()},
    ]
    monkeypatch.setattr(
        dataset_storage,
        "inspect",
        lambda conn: SimpleNamespace(get_columns=lambda table: columns),
    )
    conn = _FakeMySQLConnection()

    dataset_storage._upgrade_data_table(conn, "dataset_1")

    assert conn.statements == [
        'ALTER TABLE `dataset_1` MODIFY `ethane.u_precision` DOUBLE NULL'
    ]


def test_tables_fit_in_a_mysql_row():
    """MySQL refuses a table whose VARCHAR columns (4 bytes per character in
    utf8mb4) exceed 65535 bytes in total (TEXT doesn't count). SQLite has no such
    limit, so only this test sees it: QaBlock once failed to start on MySQL."""
    import re

    from sqlalchemy.dialects import mysql
    from sqlmodel import SQLModel

    from .. import models  # noqa: F401  (registers the tables)

    for table in SQLModel.metadata.sorted_tables:
        size = 0
        for column in table.columns:
            # The type MySQL gets (SQLModel's strings are type decorators)
            match = re.match(r"VARCHAR\((\d+)\)", column.type.compile(dialect=mysql.dialect()))
            if match:
                size += 4 * int(match.group(1))
        assert size < 65535, (table.name, size)
