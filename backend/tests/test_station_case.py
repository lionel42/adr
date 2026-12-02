"""Station codes are matched without case, like the rights on them
(`CurrentUser.can`): a code differing only by case must not create another
station, which would give every user rights on the original one."""

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from ..auth.permissions import PERM_FLAG, PERM_IMPORT, PERM_QA
from ..auth.users import create_user, load_current_user, update_user_access
from ..models import Dataset, Station, StationAccess
from ..stations import find_station, get_or_create_station, stations_differing_only_by_case
from .helpers import _login_new_user

ONE_ROW_CSV = (
    "Start;End;ethane-Value;ethane-Accuracy;ethane-Precision;ethane-Flag\n"
    "2023-01-01 00:00:00;2023-01-01 00:30:00;1.5;0.1;0.2;000\n"
)


def _import(client: TestClient, file_name: str) -> dict:
    return client.post(
        "/Import/ImportCSV",
        files={"csvFile": (file_name, ONE_ROW_CSV.encode(), "text/csv")},
        data={"dateFormat": "%Y-%m-%d %H:%M:%S"},
    ).json()


def _access_rows(session: Session, user_id: int) -> list[tuple]:
    return sorted(
        (row.station_code, row.can_qa, row.can_import, row.can_flag, row.can_delete)
        for row in session.exec(
            select(StationAccess).where(StationAccess.user_id == user_id)
        )
    )


def test_import_with_another_case_uses_the_existing_station(
    admin_client: TestClient, session: Session
):
    importer = _login_new_user(admin_client, session, "alice", ["import"])
    bob = create_user(session, "bob", "pw", roles=[], station_access=[])

    assert _import(importer, "TEST_20200101_20200102.csv")["success"] is True
    response = _import(importer, "test_20200101_20200102.csv")

    assert response["success"] is True, response
    assert session.exec(select(Station.code)).all() == ["TEST"]
    # Re-imported into the same dataset
    datasets = session.exec(select(Dataset)).all()
    assert [dataset.station_code for dataset in datasets] == ["TEST"]
    # Nobody got rights through the other case
    assert _access_rows(session, bob.id) == []


def test_find_station_ignores_case_but_prefers_an_exact_match(session: Session):
    session.add(Station(code="JFJ", display_name="JFJ"))
    session.commit()

    assert find_station(session, "jfj").code == "JFJ"
    assert find_station(session, " Jfj ").code == "JFJ"
    assert find_station(session, "OTHER") is None
    assert find_station(session, "") is None

    session.add(Station(code="jfj", display_name="jfj"))
    session.commit()
    assert find_station(session, "jfj").code == "jfj"
    assert find_station(session, "JFJ").code == "JFJ"


def test_get_or_create_station_does_not_create_another_case(session: Session):
    station, created = get_or_create_station(session, "JFJ")
    assert created is True

    station, created = get_or_create_station(session, "jfj")

    assert (station.code, created) == ("JFJ", False)


def test_rights_on_codes_differing_only_by_case_are_combined(session: Session):
    user = create_user(session, "carol", "pw", roles=[], station_access=[])
    session.add(Station(code="JFJ", display_name="JFJ"))
    session.add(Station(code="jfj", display_name="jfj"))
    session.add(StationAccess(user_id=user.id, station_code="JFJ", can_qa=True))
    session.add(StationAccess(user_id=user.id, station_code="jfj", can_flag=True))
    session.commit()

    current = load_current_user(session, user)

    assert current.can(PERM_QA, "JFJ") and current.can(PERM_FLAG, "JFJ")
    assert current.can(PERM_QA, "jfj") and current.can(PERM_FLAG, "jfj")
    assert not current.can(PERM_IMPORT, "JFJ")
    assert stations_differing_only_by_case(session) == [["JFJ", "jfj"]]


def test_admin_form_rights_use_the_existing_station(session: Session):
    session.add(Station(code="JFJ", display_name="JFJ"))
    session.commit()
    user = create_user(
        session,
        "dave",
        "pw",
        roles=[],
        station_access=[{"station": "jfj", "permissions": ["qa"]}],
    )
    assert _access_rows(session, user.id) == [("JFJ", True, False, False, False)]

    # Entries for one station are combined; a single permission may be a string
    update_user_access(
        session,
        user.id,
        [
            {"station": "jfj", "permissions": ["qa"]},
            {"station": "JFJ", "permissions": "flag"},
        ],
    )

    assert _access_rows(session, user.id) == [("JFJ", True, False, True, False)]
    assert session.exec(select(Station.code)).all() == ["JFJ"]


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ("JFJ", "Invalid station rights"),
        ({"station": "X" * 65, "permissions": ["qa"]}, "too long"),
    ],
)
def test_admin_form_rejects_invalid_station_rights(
    session: Session, entry: object, message: str
):
    user = create_user(session, "erin", "pw", roles=[], station_access=[])

    with pytest.raises(ValueError, match=message):
        update_user_access(session, user.id, [entry])
