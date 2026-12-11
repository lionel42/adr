import logging
from io import StringIO
from pathlib import Path

import pytest
from avoca.bindings.ebas import nas_to_avoca
from ebas.io.file.nasa_ames import EbasNasaAmes
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlmodel import Session, select

from ..db import upgrade_schema
from ..dataset_storage import get_qa_blocks, move_qa_metadata, qa_blocks_as_values
from ..models import Dataset, DatasetMetadata, Institution, Person, QaBlock
from .. import nas_metadata
from ..nas_metadata import (
    REQUIRED_KEYS,
    metadata_from_nas,
    normalize_value,
    qa_blocks_from_nas,
)
from .helpers import _import_csv_as, _import_test_csv, _login_new_user

NAS_FILE = Path(__file__).parent / "test_files" / "GC_offline_lev2.nas"


def _read_nas(content: str) -> EbasNasaAmes:
    nas = EbasNasaAmes()
    nas.read(StringIO(content))
    return nas


def _import_nas(client: TestClient, session: Session) -> Dataset:
    response = client.post(
        "/Import/ImportNas",
        files={"nasFile": (NAS_FILE.name, NAS_FILE.read_bytes(), "text/plain")},
    ).json()
    assert response["success"] is True, response
    return session.exec(select(Dataset)).one()


def _export_nas(client: TestClient, dataset_id: int) -> str:
    response = client.get(
        "/ExportData/ExportNASAAMES", params={"dataset_id": dataset_id}
    )
    assert response.status_code == 200, response.text
    return response.text


def _save(client: TestClient, dataset_id: int, **payload):
    payload.setdefault("values", [])
    return client.post(
        "/Manage/SaveDatasetMetadata", json={"dataset_id": dataset_id, **payload}
    )


def test_normalize_value():
    assert normalize_value("station_altitude", "74m") == "74.0 m"
    assert normalize_value("qa_date", "20120916") == "20120916"
    assert normalize_value("projects", "EMEP ACTRIS") == "EMEP, ACTRIS"
    with pytest.raises(ValueError, match="Station latitude"):
        normalize_value("station_latitude", "north")


def test_nas_export_reads_back(admin_client: TestClient, session: Session):
    """Import a NAS file, export it: ebas-io reads it back with the same data,
    flags (also those avoca doesn't know) and metadata."""
    original = _read_nas(NAS_FILE.read_text())
    dataset = _import_nas(admin_client, session)
    assert admin_client.get(
        "/ExportData/NasMissingMetadata", params={"dataset_id": dataset.id}
    ).json() == {"missing": []}

    response = admin_client.post(
        "/QATool/SetFlagsOnPoints",
        data={"pointIds": f"20140101000000_ethane_{dataset.id}", "flag": 653},
    ).json()
    assert response["success"] is True, response

    exported = _read_nas(_export_nas(admin_client, dataset.id))

    df, flags = nas_to_avoca(exported, ebas_flags=True)
    df_original, _ = nas_to_avoca(original, ebas_flags=True)
    assert df[("ethane", "C")].tolist() == df_original[("ethane", "C")].tolist()
    assert flags["ethane"].iloc[0] == (653,)

    def metadata(nas):
        return {row[2]: row[3] for row in metadata_from_nas(nas) if row[0] is None}

    exported_metadata = metadata(exported)
    for key, value in metadata(original).items():
        if key in ("period", "resolution", "comp_name"):
            continue  # recomputed by ebas-io from the data
        assert exported_metadata.get(key) == value, key

    for role in ("originator", "submitter"):
        assert [
            (p.PS_LAST_NAME, p.PS_EMAIL, p.PS_ORG_NAME, p.PS_ORCID)
            for p in exported.metadata[role]
        ] == [
            (p.PS_LAST_NAME, p.PS_EMAIL, p.PS_ORG_NAME, p.PS_ORCID)
            for p in original.metadata[role]
        ]
    assert exported.metadata.org.OR_CODE == "DE03L"
    assert exported.metadata.org.OR_NAME == "Umweltbundesamt"


def test_nas_import_creates_persons_once(admin_client: TestClient, session: Session):
    dataset = _import_nas(admin_client, session)
    _import_nas(admin_client, session)

    persons = session.exec(select(Person).order_by(Person.last_name)).all()
    assert [(p.last_name, p.email) for p in persons] == [
        ("Lastname", "name@nonsense.de"),
        ("Someone", "Someone@somewhere.no"),
    ]
    assert persons[1].orcid == "0000-0000-0000-0001"
    organization = session.get(Institution, dataset.institution_id)
    assert (organization.lab_code, organization.name) == ("DE03L", "Umweltbundesamt")


def test_column_metadata_goes_to_its_variable(
    admin_client: TestClient, session: Session
):
    dataset = _import_nas(admin_client, session)
    values = admin_client.get(
        "/Manage/GetDatasetMetadata", params={"dataset_id": dataset.id}
    ).json()["values"]
    values.append(
        {"substance": "ethane", "variable": "conc", "key": "detection_limit", "value": "3 pmol/mol"}
    )
    response = _save(admin_client, dataset.id, values=values, originator=[1], submitter=[2], institution_id=dataset.institution_id)
    assert response.status_code == 200, response.text

    exported = _read_nas(_export_nas(admin_client, dataset.id))
    limits = {
        var.metadata.title: var.metadata.get("detection_limit")
        for var in exported.variables
    }
    assert limits["ethane"] == (3.0, "pmol/mol")
    assert limits["ethene"] is None


def test_save_metadata_reports_invalid_values(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    values = [
        {"key": "mea_height", "value": "7m"},
        {"key": "mea_latitude", "value": "north"},
        {"key": "no_such_field", "value": "x"},
        {"substance": "ethane", "variable": "conc", "key": "station_code", "value": "x"},
        {"substance": "nothing", "variable": "conc", "key": "unit", "value": "ppt"},
        {"key": "datalevel", "value": "  "},
        {"key": "station_altitude", "value": "74m"},
    ]
    response = _save(admin_client, dataset.id, values=values)
    assert response.status_code == 400
    errors = {error["index"]: error["message"] for error in response.json()["errors"]}
    assert sorted(errors) == [1, 2, 3, 4, 5, 6]
    assert "Latitude" in errors[1]
    assert "Manage → Stations" in errors[6]
    assert session.exec(select(DatasetMetadata)).all() == []

    response = _save(admin_client, dataset.id, values=values[:1])
    assert response.status_code == 200, response.text
    assert response.json()["values"] == [
        {"substance": None, "variable": None, "key": "mea_height", "value": "7.0 m"}
    ]


def test_csv_dataset_can_be_completed_for_nas(
    admin_client: TestClient, session: Session
):
    test_csv = _import_test_csv(admin_client, session)
    missing = admin_client.get(
        "/ExportData/NasMissingMetadata", params={"dataset_id": test_csv.id}
    ).json()["missing"]
    assert missing[:4] == [
        "Station code in EBAS format (e.g. CH0001G)",
        "Originator",
        "Organization",
        "Submitter",
    ]
    assert len(missing) == 4 + len(REQUIRED_KEYS)

    # EBAS station code (the platform code is derived from it), revision after the data
    assert _import_csv_as(admin_client, "CH0001G_20230101_20240101.csv")["success"]
    dataset = session.exec(select(Dataset).where(Dataset.station_code == "CH0001G")).one()

    institution = admin_client.post(
        "/People/SaveInstitution",
        json={"name": "Empa", "unit": "Air Pollution", "lab_code": "CH01L", "city": "Dübendorf", "country": "Switzerland"},
    ).json()
    person = admin_client.post(
        "/People/SavePerson",
        json={"first_name": "Ada", "last_name": "Muster", "email": "ada@empa.ch", "institution_id": institution["id"]},
    ).json()
    values = {
        "datalevel": "2",
        "instr_type": "online_gc",
        "instr_name": "Empa_GC_1",
        "method": "CH01L_GC_1",
        "projects": "ACTRIS",
    }
    response = _save(
        admin_client,
        dataset.id,
        values=[{"key": k, "value": v} for k, v in values.items()],
        originator=[person["id"]],
        submitter=[person["id"]],
        institution_id=institution["id"],
    )
    assert response.status_code == 200, response.text
    # The laboratory code comes from the organization
    assert response.json()["missing"] == []

    nas = _read_nas(_export_nas(admin_client, dataset.id))
    assert nas.metadata.lab_code == "CH01L"
    assert nas.metadata.originator[0].PS_ORG_UNIT == "Air Pollution"


def test_metadata_rights(
    admin_client: TestClient, session: Session, two_station_datasets
):
    own, _ = two_station_datasets
    qa_only = _login_new_user(admin_client, session, "bob", ["qa"])
    assert qa_only.get(
        "/Manage/GetDatasetMetadata", params={"dataset_id": own.id}
    ).json()["can_edit"] is False
    assert _save(qa_only, own.id).status_code == 403

    importer = _login_new_user(admin_client, session, "carl", ["qa", "import"])
    assert _save(importer, own.id).status_code == 200

    admin_client.post(
        "/Manage/SetDatasetLocked", data={"dataset_id": own.id, "locked": True}
    )
    assert _save(importer, own.id).status_code == 423


def test_people_rights(admin_client: TestClient, session: Session, two_station_datasets):
    alice = _login_new_user(admin_client, session, "alice2", ["qa"])
    bob = _login_new_user(admin_client, session, "bob", ["qa"])
    bob_id = session.exec(select(Person)).first()  # no persons yet
    assert bob_id is None

    institution = alice.post("/People/SaveInstitution", json={"name": "Empa"}).json()
    assert alice.post(
        "/People/SaveInstitution", json={"id": institution["id"], "name": "Empa 2"}
    ).status_code == 200
    assert bob.post(
        "/People/SaveInstitution", json={"id": institution["id"], "name": "Mine"}
    ).status_code == 403

    # Bob's own details, in Alice's institution: only Bob (and the app admins) can
    # edit them, not Alice as the institution's admin
    me = bob.post(
        "/People/SavePerson",
        json={"first_name": "Bob", "last_name": "B", "institution_id": institution["id"], "is_me": True},
    ).json()
    assert bob.post(
        "/People/SavePerson", json={"first_name": "Bob", "last_name": "C", "is_me": True}
    ).status_code == 400
    bob_renamed = {"id": me["id"], "first_name": "Bob", "last_name": "Bee", "institution_id": institution["id"]}
    assert alice.post("/People/SavePerson", json=bob_renamed).status_code == 403
    assert alice.delete("/People/DeletePerson", params={"id": me["id"]}).status_code == 403
    alice_people = {p["id"]: p for p in alice.get("/People/GetData").json()["persons"]}
    assert alice_people[me["id"]]["can_edit"] is False
    assert bob.post("/People/SavePerson", json=bob_renamed).status_code == 200
    assert admin_client.post("/People/SavePerson", json=bob_renamed).status_code == 200

    # A person without account in Alice's institution: Alice can edit it as its admin
    colleague = bob.post(
        "/People/SavePerson",
        json={"first_name": "Dan", "last_name": "D", "institution_id": institution["id"]},
    ).json()
    assert alice.post(
        "/People/SavePerson",
        json={"id": colleague["id"], "first_name": "Dan", "last_name": "Dee", "institution_id": institution["id"]},
    ).status_code == 200

    # A person Alice creates without institution: only she (and admins) can edit it
    other = alice.post(
        "/People/SavePerson", json={"first_name": "Eve", "last_name": "E"}
    ).json()
    assert bob.post(
        "/People/SavePerson", json={"id": other["id"], "first_name": "X", "last_name": "Y"}
    ).status_code == 403
    assert admin_client.post(
        "/People/SavePerson", json={"id": other["id"], "first_name": "X", "last_name": "Y"}
    ).status_code == 200

    # Alice makes Bob admin of the institution
    users = {u["username"]: u["id"] for u in alice.get("/People/GetData").json()["users"]}
    assert alice.post(
        "/People/SaveInstitution",
        json={"id": institution["id"], "name": "Empa", "admins": [users["alice2"], users["bob"]]},
    ).status_code == 200
    data = bob.get("/People/GetData").json()
    assert data["institutions"][0]["can_edit"] is True
    assert data["me"]["person_id"] == me["id"]

    # Persons or institutions in use can't be deleted
    assert bob.delete("/People/DeleteInstitution", params={"id": institution["id"]}).status_code == 400
    assert alice.delete("/People/DeletePerson", params={"id": other["id"]}).status_code == 200


def test_upgrade_schema_adds_columns_and_drops_old_metadata(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE datasetmetadata (id INTEGER PRIMARY KEY, dataset_id INTEGER,"
                " key VARCHAR(128), value VARCHAR(4096))"
            )
        )
        conn.execute(
            text("INSERT INTO datasetmetadata VALUES (1, 1, 'org', '{\"OR_CODE\": 1}')")
        )
    from sqlmodel import SQLModel

    SQLModel.metadata.create_all(engine)
    upgrade_schema(engine)
    upgrade_schema(engine)  # nothing left to do

    columns = {col["name"] for col in inspect(engine).get_columns("datasetmetadata")}
    assert {"substance", "variable"} <= columns
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM datasetmetadata")).scalar() == 0


@pytest.fixture(autouse=True)
def _quiet_ebas():
    # ebas-io logs a warning for every variable without boundary check
    logging.getLogger("EbasNasaAmes").setLevel(logging.ERROR)


def test_station_institution_is_the_default_organization(
    admin_client: TestClient, session: Session, two_station_datasets
):
    own, _ = two_station_datasets
    institution = admin_client.post(
        "/People/SaveInstitution", json={"name": "Empa", "lab_code": "CH01L"}
    ).json()

    user = _login_new_user(admin_client, session, "bob", ["qa"])
    response = user.post(
        "/Authenticate/SetStationInstitution",
        data={"code": "TEST", "institution_id": institution["id"]},
    )
    assert response.status_code == 403
    response = admin_client.post(
        "/Authenticate/SetStationInstitution",
        data={"code": "TEST", "institution_id": institution["id"]},
        follow_redirects=False,
    )
    assert response.headers["location"] == "/Manage/Stations?updated=1"

    missing = admin_client.get(
        "/ExportData/NasMissingMetadata", params={"dataset_id": own.id}
    ).json()["missing"]
    assert "Organization" not in missing and "Laboratory code" not in missing
    payload = admin_client.get(
        "/Manage/GetDatasetMetadata", params={"dataset_id": own.id}
    ).json()
    assert payload["institution_id"] is None
    assert payload["station_institution"] == "Empa"

    nas_text = admin_client.get(
        "/ExportData/ExportNASAAMES", params={"dataset_id": own.id}
    ).text
    assert "CH01L, Empa" in nas_text.splitlines()[2]

    # An institution with stations can't be deleted
    assert admin_client.delete(
        "/People/DeleteInstitution", params={"id": institution["id"]}
    ).status_code == 400


def test_manage_tabs_for_a_user_without_rights(
    admin_client: TestClient, session: Session, two_station_datasets
):
    own, _ = two_station_datasets
    user = _login_new_user(admin_client, session, "bob", ["qa"])
    for url in ("/Manage", "/Manage/People", "/Manage/Institutions", "/Manage/Stations"):
        page = user.get(url)
        assert page.status_code == 200, url
        assert 'class="nav-link active"' in page.text, url
    assert "Only administrators can add stations" in user.get("/Manage/Stations").text
    assert "Add station" in admin_client.get("/Manage/Stations").text

    moved = user.get("/People", follow_redirects=False)
    assert moved.headers["location"] == "/Manage/People"

    info = user.get("/QATool/GetDatasetInfo", params={"dataset_id": own.id}).json()
    assert info["rights"] == ["qa"]


def test_station_metadata(admin_client: TestClient, session: Session, two_station_datasets):
    from ..models import StationMetadata

    own, _ = two_station_datasets
    page = admin_client.post(
        "/Manage/SaveStationMetadata",
        data={"code": "TEST", "station_name": "Test", "station_latitude": "north"},
    )
    assert "Latitude must be float" in page.text
    assert session.exec(select(StationMetadata)).all() == []

    response = admin_client.post(
        "/Manage/SaveStationMetadata",
        data={"code": "TEST", "station_name": "Test", "station_altitude": "74m"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    payload = admin_client.get(
        "/Manage/GetDatasetMetadata", params={"dataset_id": own.id}
    ).json()
    assert payload["station_values"] == [
        {"tag": "Station name", "value": "Test"},
        {"tag": "Station altitude", "value": "74.0 m"},
    ]  # in the order of the NAS header
    assert not any(field["key"].startswith("station_") for field in payload["fields"])
    nas_text = admin_client.get(
        "/ExportData/ExportNASAAMES", params={"dataset_id": own.id}
    ).text
    assert "Station altitude:" in nas_text and "74.0 m" in nas_text

    qa_only = _login_new_user(admin_client, session, "bob", ["qa"])
    assert "Read-only" in qa_only.get("/Manage/StationMetadata", params={"code": "TEST"}).text
    assert qa_only.post(
        "/Manage/SaveStationMetadata", data={"code": "TEST", "station_name": "X"}
    ).status_code == 403


def test_station_metadata_needs_qa_on_that_station(
    admin_client: TestClient, session: Session
):
    from ..stations import create_station

    _import_test_csv(admin_client, session)
    create_station(session, "OTHER")
    qa_on_test = _login_new_user(admin_client, session, "bob", ["qa"])

    def page(code: str):
        return qa_on_test.get(
            "/Manage/StationMetadata", params={"code": code}, follow_redirects=False
        )

    assert page("TEST").status_code == 200
    # Another station, and one that doesn't exist: refused alike
    for code in ("OTHER", "NOSUCH"):
        response = page(code)
        assert response.status_code == 303, code
        assert response.headers["location"] == "/Authenticate/AccessDenied"
    assert admin_client.get(
        "/Manage/StationMetadata", params={"code": "OTHER"}
    ).status_code == 200

    # The station list links only the metadata the user can see
    stations = qa_on_test.get("/Manage/Stations").text
    assert "/Manage/StationMetadata?code=TEST" in stations
    assert "/Manage/StationMetadata?code=OTHER" not in stations


def test_nas_import_fills_station_metadata(admin_client: TestClient, session: Session):
    from ..models import StationMetadata

    dataset = _import_nas(admin_client, session)
    station = {
        row.key: row.value
        for row in session.exec(select(StationMetadata).where(StationMetadata.station_code == "DE0002R"))
    }
    assert station["station_name"] == "Waldhof"
    assert station["station_altitude"] == "74.0 m"
    keys = {row.key for row in session.exec(select(DatasetMetadata))}
    assert not any(key.startswith("station_") for key in keys)

    # A value edited on the station is not overwritten by a new import
    admin_client.post(
        "/Manage/SaveStationMetadata", data={"code": "DE0002R", "station_name": "Waldhof 2"}
    )
    _import_nas(admin_client, session)
    session.expire_all()
    assert session.exec(
        select(StationMetadata.value).where(StationMetadata.key == "station_name")
    ).one() == "Waldhof 2"
    assert dataset.id


def test_station_values_of_datasets_move_to_the_station(
    admin_client: TestClient, session: Session
):
    from ..dataset_storage import move_station_metadata
    from ..models import StationMetadata
    from ..nas_metadata import STATION_KEYS

    dataset = _import_test_csv(admin_client, session)
    session.add(DatasetMetadata(dataset_id=dataset.id, key="station_name", value="Old"))
    session.add(DatasetMetadata(dataset_id=dataset.id, key="datalevel", value="2"))
    session.commit()

    move_station_metadata(session.get_bind(), STATION_KEYS)
    session.expire_all()
    assert [(r.key, r.value) for r in session.exec(select(StationMetadata))] == [
        ("station_name", "Old")
    ]
    assert [r.key for r in session.exec(select(DatasetMetadata))] == ["datalevel"]


def test_suggested_values_are_accepted():
    """The suggestions come from ebas-io's lists: each must pass its own check."""
    from ..ebas_masterdata import dependent_suggestions, suggestions

    lists = suggestions()
    assert "online_gc" in lists["instr_type"]
    assert "Zero/negative impossible" in lists["zero_negative"]
    assert "ACTRIS" in lists["projects"] and "ACTRIS-VOC-1" in lists["qm_id"]
    for key, values in lists.items():
        if key in ("station_setting", "station_landuse", "station_gaw_type"):
            continue  # not checked by ebas-io, values used by EBAS stations
        for value in values:
            normalize_value(key, value)
    methods = dependent_suggestions()["std_method"]
    assert methods["on"] == "instr_type"
    assert "SOP=ACTRIS_VOC_2014" in methods["values"]["online_gc"]


def test_ebas_station_and_organizations(admin_client: TestClient):
    station = admin_client.get("/Manage/EbasStation", params={"code": "CH0001G"}).json()
    assert station["found"] is True
    assert station["values"]["station_name"] == "Jungfraujoch"
    assert station["values"]["platform_code"] == "CH0001S"
    assert station["lab_code"] == "CH01L"
    for key, value in station["values"].items():
        normalize_value(key, value)
    assert admin_client.get(
        "/Manage/EbasStation", params={"code": "TEST"}
    ).json() == {"found": False}

    organizations = admin_client.get("/People/EbasOrganizations").json()
    uba = next(org for org in organizations if org["lab_code"] == "DE03L")
    assert (uba["name"], uba["city"]) == ("Umweltbundesamt", "Langen")
    suggestions = admin_client.get("/Manage/MetadataSuggestions").json()
    assert "instr_type" in suggestions["lists"] and "cal_scale" in suggestions["dependent"]


def test_suggestions_have_ebas_explanations(admin_client: TestClient):
    texts = admin_client.get("/Manage/MetadataSuggestions").json()["descriptions"]
    assert texts["instr_type"]["online_crds"] == "Cavity ringdown spectrometry"
    assert texts["station_wmo_region"]["1"] == "Africa"
    # Laboratories by name, not by their notes
    assert texts["lab_code"]["DE03L"] == "Umweltbundesamt (UBA-LA)"


def test_unnumbered_qa_blocks_get_the_free_numbers():
    blocks = [
        {"qa_number": -1, "qm_id": "first unnumbered"},
        {"qa_number": 1, "qm_id": "one"},
        {"qa_number": None, "qm_id": "second unnumbered"},
        {"qa_number": 3, "qm_id": "three"},
        {"qa_number": -1, "qm_id": "third unnumbered"},
    ]

    numbered = nas_metadata.numbered_qa_blocks(blocks)

    assert [(number, qa["qm_id"]) for number, qa in numbered] == [
        (2, "first unnumbered"),
        (1, "one"),
        (4, "second unnumbered"),
        (3, "three"),
        (5, "third unnumbered"),
    ]


def _save_qa_blocks(client: TestClient, dataset_id: int, qa_blocks: list[dict]):
    """Save QA blocks, keeping the other metadata as it is."""
    current = client.get(
        "/Manage/GetDatasetMetadata", params={"dataset_id": dataset_id}
    ).json()
    return _save(
        client,
        dataset_id,
        values=current["values"],
        institution_id=current["institution_id"],
        originator=current["originator"],
        submitter=current["submitter"],
        qa_blocks=qa_blocks,
    )


def _qa_blocks(session: Session, dataset_id: int) -> list[tuple]:
    """(substance, variable, values) of each block, + the parent's index for an
    override."""
    return [
        (block.substance, block.variable, block.values)
        + (() if block.parent is None else (block.parent,))
        for block in qa_blocks_as_values(get_qa_blocks(session, dataset_id))
    ]


ACTRIS_QA = {
    "qm_id": "ACTRIS-VOC-1",
    "qa_date": "20120916",
    "qa_doc_url": "https://doi.org/10.5194/amt-8-2715-2015",
}


def test_nas_import_stores_qa_blocks(admin_client: TestClient, session: Session):
    dataset = _import_nas(admin_client, session)

    assert _qa_blocks(session, dataset.id) == [(None, None, ACTRIS_QA)]
    keys = {row.key for row in session.exec(select(DatasetMetadata))}
    assert not any(key.startswith("qa") for key in keys)


def test_any_number_of_qa_blocks_round_trip(admin_client: TestClient, session: Session):
    """Saved on the Manage page, exported as QA1, QA2..., imported back unchanged
    (no limit on the number of blocks; a measure may be listed several times).
    ebas-io checks the dates against the measure: ACTRIS-VOC-1 was in 2012."""
    dataset = _import_nas(admin_client, session)
    blocks = [
        {"substance": None, "variable": None, "values": {"qm_id": "ACTRIS-VOC-1", "qa_date": f"20120{month}16"}}
        for month in range(1, 6)
    ] + [
        {"substance": "ethane", "variable": "conc", "values": {"qm_id": "ACTRIS-VOC-1", "qa_date": "20121116", "qm_desc": " "}},
        # The bias of ethane in global block 2 (QA2)
        {"substance": "ethane", "variable": "conc", "parent": 1, "values": {"qa_bias": "5%"}},
    ]
    response = _save_qa_blocks(admin_client, dataset.id, blocks)
    assert response.status_code == 200, response.json()
    saved = _qa_blocks(session, dataset.id)
    assert len(saved) == 7
    # Per column: its overrides first, then its own blocks (as numbered in the file)
    assert saved[5:] == [
        ("ethane", "conc", {"qa_bias": "5.0 %"}, 1),
        ("ethane", "conc", {"qm_id": "ACTRIS-VOC-1", "qa_date": "20121116"}),
    ]

    content = _export_nas(admin_client, dataset.id)
    assert "QA5 measure ID:" in content
    # The override has its global block's number; the column's own block comes after
    assert "QA2 bias=5.0 %" in content
    assert "QA6 measure ID=ACTRIS-VOC-1" in content

    exported = [
        (block.substance, block.variable, block.values)
        + (() if block.parent is None else (block.parent,))
        for block in qa_blocks_from_nas(_read_nas(content))
    ]
    assert exported == saved

    # Re-importing the export matches each block to a stored one: nothing added
    response = admin_client.post(
        "/Import/ImportNas",
        files={"nasFile": (NAS_FILE.name, content.encode(), "text/plain")},
    ).json()
    assert response["success"] is True, response
    assert _qa_blocks(session, dataset.id) == saved


def test_nas_reimport_merges_qa_blocks(admin_client: TestClient, session: Session):
    dataset = _import_nas(admin_client, session)
    stored = session.exec(select(QaBlock)).one()
    stored.qa_outcome = "pass"  # not in the file: kept
    stored.qa_doc_url = "https://example.org/edited"  # the file's value wins
    session.add(stored)
    session.add(QaBlock(dataset_id=dataset.id, position=5, qm_id="ACTRIS-VOC-2", qa_date="20200101"))
    session.commit()

    _import_nas(admin_client, session)

    assert _qa_blocks(session, dataset.id) == [
        (None, None, {**ACTRIS_QA, "qa_outcome": "pass"}),
        (None, None, {"qm_id": "ACTRIS-VOC-2", "qa_date": "20200101"}),
    ]


def test_invalid_qa_values_are_reported(admin_client: TestClient, session: Session):
    dataset = _import_nas(admin_client, session)

    response = _save_qa_blocks(
        admin_client,
        dataset.id,
        [
            {"values": {"qm_id": "ACTRIS-VOC-1", "qa_date": "yesterday"}},
            {"substance": "benzene", "variable": "conc", "values": {"qm_id": "ACTRIS-VOC-1"}},
            {"values": {"station_code": "X"}},
        ],
    )

    assert response.status_code == 400
    errors = response.json()["qa_errors"]
    assert [(error["index"], error["key"]) for error in errors] == [
        (0, "qa_date"),
        (1, None),
        (2, "station_code"),
    ]
    # Nothing saved
    assert _qa_blocks(session, dataset.id) == [(None, None, ACTRIS_QA)]


def test_qa_metadata_of_older_versions_moves_to_qa_blocks(
    admin_client: TestClient, session: Session
):
    dataset = _import_test_csv(admin_client, session)
    for substance, variable, key, value in [
        (None, None, "qa1.qm_id", "ACTRIS-VOC-1"),
        (None, None, "qa1.qa_date", "20120916"),
        (None, None, "qa2.qm_id", "ACTRIS-VOC-2"),
        ("ethane", "conc", "qa1.qm_id", "ACTRIS-VOC-3"),
        (None, None, "instr_type", "online_gc"),
    ]:
        session.add(
            DatasetMetadata(
                dataset_id=dataset.id, substance=substance, variable=variable, key=key, value=value
            )
        )
    session.commit()

    move_qa_metadata(session.get_bind())
    move_qa_metadata(session.get_bind())  # nothing left to do

    session.expire_all()
    assert _qa_blocks(session, dataset.id) == [
        (None, None, {"qm_id": "ACTRIS-VOC-1", "qa_date": "20120916"}),
        (None, None, {"qm_id": "ACTRIS-VOC-2"}),
        # A column's block with the number of a global block overrides it
        ("ethane", "conc", {"qm_id": "ACTRIS-VOC-3"}, 0),
    ]
    keys = [row.key for row in session.exec(select(DatasetMetadata))]
    assert keys == ["instr_type"]


def test_nas_persons_with_the_same_name_but_another_email_are_not_merged(
    session: Session,
):
    from ..people import find_or_create_person

    def person(first, last, email=None):
        return find_or_create_person(
            session, {"PS_FIRST_NAME": first, "PS_LAST_NAME": last, "PS_EMAIL": email}, None
        )

    anna = person("Anna", "Müller", "anna@empa.ch")
    # Same email: the same person, whatever the spelling of the name
    assert person("Anna", "Mueller", "Anna@Empa.ch").id == anna.id
    # Same name without email: taken as the same person
    assert person("anna", "müller").id == anna.id
    # Same name, another email: someone else
    other = person("Anna", "Müller", "anna.mueller@uni.ch")
    assert other.id != anna.id

    # A person known without email matches the same name with an email
    bob = person("Bob", "Brown")
    assert person("Bob", "Brown", "bob@empa.ch").id == bob.id


def test_reimport_doesnt_duplicate_qa_blocks_without_measure_id(
    admin_client: TestClient, session: Session
):
    from ..dataset_storage import merge_qa_blocks
    from ..nas_metadata import QaBlockValues

    dataset = _import_test_csv(admin_client, session)
    blocks = [
        QaBlockValues(None, None, {"qm_desc": "Audit", "qa_date": "20200101"}),
        QaBlockValues("ethane", "conc", {"qa_outcome": "pass"}),
    ]
    for _ in range(2):  # the same file imported twice
        merge_qa_blocks(session, dataset.id, blocks)
        session.commit()
    assert _qa_blocks(session, dataset.id) == [
        (None, None, {"qm_desc": "Audit", "qa_date": "20200101"}),
        ("ethane", "conc", {"qa_outcome": "pass"}),
    ]

    # Another block without measure ID is added
    merge_qa_blocks(
        session, dataset.id, [QaBlockValues(None, None, {"qm_desc": "Audit", "qa_date": "20210101"})]
    )
    session.commit()
    assert len(_qa_blocks(session, dataset.id)) == 3


def test_upgrade_schema_recreates_the_old_dataset_variables(tmp_path, caplog):
    """The variables of generic datasets were first one per substance: the
    table is created again (with its new unique constraint), the generic
    datasets imported before are named."""
    from datetime import UTC, datetime

    from sqlmodel import Session, SQLModel

    from ..models import Dataset

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    SQLModel.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE datasetvariable"))
        conn.execute(
            text(
                "CREATE TABLE datasetvariable (id INTEGER PRIMARY KEY, dataset_id "
                "INTEGER, substance VARCHAR(64), position INTEGER, comp_name "
                "VARCHAR(128), title VARCHAR(64), unit VARCHAR(64), statistics "
                "VARCHAR(64), matrix VARCHAR(64), characteristics TEXT, "
                "CONSTRAINT uq_datasetvariable_name UNIQUE (dataset_id, substance))"
            )
        )
        conn.execute(
            text(
                "INSERT INTO datasetvariable (dataset_id, substance, position, "
                "comp_name, characteristics) VALUES (1, 'ebc-w1', 0, 'ebc', '{}')"
            )
        )
    with Session(engine) as session:
        session.add(
            Dataset(
                id=1,
                name="AE33",
                station_code="CH0001G",
                data_type="generic",
                revision=datetime(2026, 12, 1, tzinfo=UTC),
                start_date=datetime(2026, 11, 1, tzinfo=UTC),
                creation_date=datetime(2026, 12, 1, tzinfo=UTC),
            )
        )
        session.commit()

    upgrade_schema(engine)
    upgrade_schema(engine)  # nothing left to do

    assert "AE33 (id 1)" in caplog.text
    with engine.begin() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM datasetvariable")).scalar() == 0
        # Two variables of a substance
        for variable in ("a", "b"):
            conn.execute(
                text(
                    "INSERT INTO datasetvariable (dataset_id, substance, variable, "
                    "position, comp_name, characteristics) "
                    f"VALUES (1, '370nm', '{variable}', 0, 'ebc', '{{}}')"
                )
            )
