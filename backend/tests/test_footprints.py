import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from ..dataset_storage import set_station_metadata
from ..ebas_masterdata import footprint_station_code
from .helpers import _import_test_csv

# From the EBAS station list shipped with ebas-io: Jungfraujoch is CH0001G, GAW id JFJ


@pytest.mark.parametrize(
    ("code", "gaw_id", "expected"),
    [
        # Our station code is already the EBAS code
        ("CH0001G", None, "CH0001G"),
        ("ch0001g", None, "CH0001G"),
        # Station named by its GAW id
        ("JFJ", None, "CH0001G"),
        # GAW id from the station's metadata
        ("TEST", "JFJ", "CH0001G"),
        ("TEST", "jfj", "CH0001G"),
        # Not found in EBAS: the GAW id given by the user, as given
        ("TEST", "NOPE", "NOPE"),
        ("TEST", "nope", "nope"),
        # A GAW id shared by several EBAS stations
        ("TEST", "PSU", "PSU"),
        # Nothing to go by
        ("TEST", None, None),
        ("TEST", "", None),
    ],
)
def test_footprint_station_code(code: str, gaw_id: str | None, expected: str | None):
    assert footprint_station_code(code, gaw_id) == expected


def test_point_has_the_footprint_station(admin_client: TestClient, session: Session):
    dataset = _import_test_csv(admin_client, session)
    point_id = f"20230101005659_ethane_{dataset.id}"

    def footprint_station():
        response = admin_client.get("/QATool/GetPoint", params={"pointId": point_id})
        assert response.status_code == 200, response.text
        point = response.json()
        return point["footprintStation"], point["stationGawId"]

    assert footprint_station() == (None, None)

    set_station_metadata(session, dataset.station_code, {"station_gaw_id": "JFJ"})
    session.commit()
    assert footprint_station() == ("CH0001G", "JFJ")

    # A GAW id EBAS doesn't know is used as given
    set_station_metadata(session, dataset.station_code, {"station_gaw_id": "XYZ"})
    session.commit()
    assert footprint_station() == ("XYZ", "XYZ")
