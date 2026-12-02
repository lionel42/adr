from io import StringIO
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from ..models import Dataset
from ..auth.users import create_user


def _import_test_csv(admin_client: TestClient, session: Session) -> Dataset:
    test_file = Path(__file__).parent / "test_files" / "TEST_20200101_20200102.csv"
    response = admin_client.post(
        "/Import/ImportCSV",
        files={"csvFile": (test_file.name, test_file.read_bytes(), "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    )
    assert response.json().get("success") is True, response.json()
    return session.exec(select(Dataset)).first()


def _import_csv_as(client: TestClient, filename: str) -> dict:
    test_file = Path(__file__).parent / "test_files" / "TEST_20200101_20200102.csv"
    return client.post(
        "/Import/ImportCSV",
        files={"csvFile": (filename, test_file.read_bytes(), "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    ).json()


def _shown_error(client: TestClient, response) -> str:
    """The page an action redirected to after an error, which shows the error
    (kept in the session, not in the address)."""
    assert response.status_code == 303, response.text
    return client.get(response.headers["location"]).text


def _login_new_user(
    app_client: TestClient, session: Session, username: str, permissions: list[str]
) -> TestClient:
    """Create a non-admin user with `permissions` on station TEST only, and log in."""
    create_user(
        session,
        username=username,
        password="pw",
        roles=[],
        station_access=[{"station": "TEST", "permissions": permissions}],
    )
    user_client = TestClient(app_client.app)
    login = user_client.post(
        "/Authenticate/SignIn", data={"username": username, "password": "pw"}
    )
    assert login.status_code == 200, login.content
    return user_client


def _import_flagged_csv(
    client: TestClient, a_flags: list[str], b_flags: list[str], b_values: list[str]
) -> dict:
    """Two substances (A, B), 4 hourly points; each point ends where the next starts."""
    lines = ["Start;End;A-Value;A-Accuracy;A-Precision;A-Flag;B-Value;B-Accuracy;B-Precision;B-Flag"]
    for i, (a_flag, b_flag, b_value) in enumerate(zip(a_flags, b_flags, b_values)):
        lines.append(
            f"2023-01-01 0{i}:00:00;2023-01-01 0{i + 1}:00:00;"
            f"1.5;0.1;0.2;{a_flag};{b_value};0.1;0.2;{b_flag}"
        )
    return client.post(
        "/Import/ImportCSV",
        files={
            "csvFile": (
                "TEST_20200101_20200102.csv",
                ("\n".join(lines) + "\n").encode("utf-8"),
                "text/csv",
            )
        },
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    ).json()


def _export_csv(client: TestClient, dataset_id: int) -> pd.DataFrame:
    response = client.get("/ExportData/ExportCSV", params={"dataset_id": dataset_id})
    assert response.status_code == 200, response.text
    return pd.read_csv(StringIO(response.text), sep=";", comment="#", dtype=str)


IMPORTED_A_FLAGS = ["147559", "", "0.559", "653"]


IMPORTED_B_FLAGS = ["000", "999", "", ""]


IMPORTED_B_VALUES = ["1.5", "9999", "1.5", "1.5"]
