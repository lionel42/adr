"""Reference lists of EBAS ("master data"), as shipped offline with ebas-io.

ebas-io checks many metadata values against these lists (e.g. instrument types).
They are used here to suggest values, and to fill in a station's metadata or an
institution from EBAS. The lists are a snapshot of the installed ebas-io version.
"""

import importlib
from functools import cache
from typing import Any

from .nas_metadata import FIELDS, QA_FIELDS, format_value

# Field -> list (`EbasMaster<code>.META`, keys are the allowed values)
_LISTS = {
    "statistics": "SC",
    "station_wmo_region": "SW",
    "regime": "RE",
    "matrix": "MA",
    "lab_code": "OR",
    "ana_lab_code": "OR",
    "ext_lab": "OR",
    "instr_type": "FT",
    "ana_technique": "AY",
    "inlet_type": "IT",
    "inlet_tube_material": "IM",
    "filter_prefiring": "FP",
    "sample_prep": "SP",
    "artifact_corr": "AC",
    "charring_corr": "CC",
    "ozone_corr": "OC",
    "watervapor_corr": "WC",
    "zero_span_type": "ZT",
    "hum_temp_ctrl": "HT",
    "vol_std_temp": "VT",
    "vol_std_pressure": "VP",
    "zero_negative": "ZN",
    "projects": "PR",
    "qm_id": "QM",
    "qa_outcome": "QO",
}
# Field -> (list, field it depends on): the list's keys are tuples
# (value of that field, ..., allowed value)
_DEPENDENT = {
    "std_method": ("SM", "instr_type"),
    "medium": ("MD", "instr_type"),
    "sensor_type": ("SE", "instr_type"),
    "cal_scale": ("CA", "component"),
    "abs_cross_section": ("AX", "component"),
}
# Fields ebas-io doesn't check, but with values used by the EBAS stations
_STATION_LIST_FIELDS = {
    "station_setting": "SS_STATION_SETTING",
    "station_landuse": "SL_STATION_LANDUSE",
    "station_gaw_type": "SG_STATION_GAW_TYPE",
}
# Module of a list's class, when not its code in lower case
_MODULES = {"OR": "org", "QM": "qm_qv", "QO": "qm_qv"}


def _meta(code: str) -> dict:
    module = importlib.import_module(
        f"ebas.domain.masterdata.{_MODULES.get(code, code.lower())}"
    )
    return getattr(module, f"EbasMaster{code}").META


def _is_field(key: str) -> bool:
    """A metadata field, or a field of the QA blocks (e.g. qm_id)."""
    return key in FIELDS or key in QA_FIELDS


@cache
def suggestions() -> dict[str, list[str]]:
    """Allowed values of the fields that have a fixed list (and the values EBAS
    stations use for setting, land use and GAW type)."""
    result = {}
    for key, code in _LISTS.items():
        if _is_field(key):
            result[key] = sorted({str(value) for value in _meta(code)}, key=str.lower)
    stations = _meta("ST").values()
    for key, name in _STATION_LIST_FIELDS.items():
        values = {station[name] for station in stations if station.get(name)}
        result[key] = sorted(values, key=str.lower)
    return result


def _description(code: str, value: str, entry: dict) -> str | None:
    """What a list says about one of its values: its name (e.g. the full name of a
    project or laboratory), else its description."""
    for name in (f"{code}_NAME", f"{code}_DESC"):
        text = entry.get(name)
        if text and str(text) != value:
            # Laboratories are often known by their acronym (e.g. Empa)
            if entry.get(f"{code}_ACRONYM"):
                return f"{text} ({entry[f'{code}_ACRONYM']})"
            return str(text)
    return None


@cache
def descriptions() -> dict[str, dict[str, str]]:
    """Explanations of suggested values, where the lists have one:
    field -> value -> text (e.g. instr_type: online_crds -> Cavity ringdown...)."""
    result = {}
    sources = {key: code for key, code in _LISTS.items()}
    sources.update({key: code for key, (code, _) in _DEPENDENT.items()})
    for key, code in sources.items():
        texts = {}
        for entry_key, entry in _meta(code).items():
            value = str(entry_key[-1] if isinstance(entry_key, tuple) else entry_key)
            text = _description(code, value, entry)
            if text:
                texts[value] = text
        if texts and _is_field(key):
            result[key] = texts
    return result


@cache
def dependent_suggestions() -> dict[str, dict[str, Any]]:
    """Allowed values of fields whose list depends on another value: for each field,
    `on` (instr_type or component) and `values` (that value -> allowed values)."""
    result = {}
    for key, (code, depends_on) in _DEPENDENT.items():
        if key not in FIELDS:
            continue
        values: dict[str, set[str]] = {}
        for entry in _meta(code):
            values.setdefault(str(entry[0]), set()).add(str(entry[-1]))
        result[key] = {
            "on": depends_on,
            "values": {k: sorted(v, key=str.lower) for k, v in values.items()},
        }
    return result


# Station list field -> station metadata field
_STATION_FIELDS = {
    "ST_NAME": "station_name",
    "ST_WDCA_ID": "station_wdca_id",
    "ST_GAW_ID": "station_gaw_id",
    "ST_GAW_NAME": "station_gaw_name",
    "ST_AIRS_ID": "station_airs_id",
    "ST_OTHER_ID": "station_other_ids",
    "ST_STATE_CODE": "station_state_code",
    "SL_STATION_LANDUSE": "station_landuse",
    "SS_STATION_SETTING": "station_setting",
    "SG_STATION_GAW_TYPE": "station_gaw_type",
    "SW_STATION_WMO_REGION": "station_wmo_region",
    "ST_LATITUDE": "station_latitude",
    "ST_LONGITUDE": "station_longitude",
    "ST_ALTITUDE_ASL": "station_altitude",
}


def ebas_station(code: str) -> dict[str, Any] | None:
    """The station metadata EBAS has for a station code, or None if unknown.

    Returns `values` (field -> text, as stored) and `lab_code`, the EBAS code of
    the station's organization.
    """
    station = _meta("ST").get(code)
    if station is None:
        return None
    values = {
        key: format_value(key, station[name])
        for name, key in _STATION_FIELDS.items()
        if station.get(name) not in (None, "")
    }
    if station.get("PF_PLATFORM"):
        # e.g. DE0002R -> platform DE0002S
        values["platform_code"] = code[:-1] + station["PF_PLATFORM"]
    return {"values": values, "lab_code": station.get("OR_CODE")}


@cache
def _stations_by_gaw_id() -> dict[str, list[str]]:
    """GAW id (upper case) -> EBAS codes of the stations with that id."""
    result: dict[str, list[str]] = {}
    for code, station in _meta("ST").items():
        gaw_id = (station.get("ST_GAW_ID") or "").strip().upper()
        if gaw_id:
            result.setdefault(gaw_id, []).append(code)
    return result


def footprint_station_code(code: str, gaw_id: str | None = None) -> str | None:
    """The station code the footprint images of one of our stations are named by
    (e.g. CH0001G), or None if there is nothing to go by.

    `code` itself if EBAS knows it, else the EBAS station with the GAW id `gaw_id`
    (or `code`, for stations named by their GAW id, e.g. JFJ), else `gaw_id` as
    given by the user.
    """
    code = code.strip().upper()
    if code in _meta("ST"):
        return code
    for candidate in (gaw_id, code):
        matches = _stations_by_gaw_id().get((candidate or "").strip().upper(), [])
        if len(matches) == 1:
            return matches[0]
    return gaw_id or None


@cache
def ebas_flag_validity() -> dict[int, str]:
    """EBAS flag -> its validity: V (valid), I (invalid), M (missing) or H."""
    return {int(flag): entry["FL_VALIDITY"] for flag, entry in _meta("FL").items()}


@cache
def ebas_organizations() -> list[dict[str, str | None]]:
    """The organizations (laboratories) EBAS knows, as institution fields."""
    organizations = [
        {
            "lab_code": code,
            "name": org.get("OR_NAME"),
            "acronym": org.get("OR_ACRONYM"),
            "unit": org.get("OR_UNIT"),
            "address_line1": org.get("OR_ADDR_LINE1"),
            "address_line2": org.get("OR_ADDR_LINE2"),
            "zip": org.get("OR_ADDR_ZIP"),
            "city": org.get("OR_ADDR_CITY"),
            "country": org.get("OR_ADDR_COUNTRY"),
        }
        for code, org in _meta("OR").items()
    ]
    return sorted(organizations, key=lambda org: org["lab_code"])
