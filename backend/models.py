from datetime import datetime
from sqlalchemy import Column, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlmodel import Field, Relationship, SQLModel


STATION_CODE_MAX_LEN = 8
SUBSTANCES_MAX_LEN = 64
# Characters of a station or dataset metadata value
METADATA_VALUE_MAX_LEN = 4096

# Substance names are case-sensitive (`CO` and `Co` are different substances):
# MySQL compares text case-insensitively unless the collation is a _bin one.
# SQLite compares case-sensitively by default.
SUBSTANCE_NAME_COLLATION = "utf8mb4_bin"
SUBSTANCE_NAME_TYPE = String(SUBSTANCES_MAX_LEN).with_variant(
    mysql.VARCHAR(
        SUBSTANCES_MAX_LEN, charset="utf8mb4", collation=SUBSTANCE_NAME_COLLATION
    ),
    "mysql",
    "mariadb",
)

DATASET_NAME_MAX_LEN = 128


class Station(SQLModel, table=True):
    code: str = Field(primary_key=True, max_length=STATION_CODE_MAX_LEN)
    display_name: str = Field(max_length=128)
    is_active: bool = Field(default=True)
    # Default organization of the station's datasets in NAS files
    institution_id: int | None = Field(default=None, foreign_key="institution.id")


class StationMetadata(SQLModel, table=True):
    """One EBAS station metadata value (e.g. station_latitude), see `nas_metadata`."""

    __table_args__ = (
        UniqueConstraint("station_code", "key", name="UQ_StationMetadata_Station_Key"),
    )

    id: int | None = Field(default=None, primary_key=True)
    station_code: str = Field(foreign_key="station.code", max_length=STATION_CODE_MAX_LEN)
    key: str = Field(max_length=128)
    value: str = Field(max_length=METADATA_VALUE_MAX_LEN)


class DatasetSubstanceLink(SQLModel, table=True):
    dataset_id: int | None = Field(
        default=None, foreign_key="dataset.id", primary_key=True
    )
    substance_id: int | None = Field(
        default=None, foreign_key="substance.id", primary_key=True
    )


class DatasetBase(SQLModel):
    name: str | None = Field(default=None, max_length=DATASET_NAME_MAX_LEN)
    revision: datetime
    start_date: datetime
    creation_date: datetime

    station_code: str = Field(foreign_key="station.code")


# One dataset per station, start date and revision: two imports of the same new
# file at the same moment can't create it twice (see db.add_dataset_unique_index)
DATASET_UNIQUE_INDEX = "uq_dataset_station_start_revision"


class Dataset(DatasetBase, table=True):
    __table_args__ = (
        Index(DATASET_UNIQUE_INDEX, "station_code", "start_date", "revision", unique=True),
    )

    id: int | None = Field(primary_key=True, default=None)
    locked: bool = Field(default=False)
    # Organization of the NAS file header (EBAS `org`)
    institution_id: int | None = Field(default=None, foreign_key="institution.id")
    # What the data is, avoca's NasDataType value of the last NAS file imported:
    # GENERIC_DATA_TYPE for instruments other than gas chromatographs (a column
    # per NAS variable, see DatasetVariable), else gas chromatograph data
    # (gc_raw, gc_concs; NULL for CSV imports and datasets from before the
    # column). Only GENERIC_DATA_TYPE changes how the dataset is handled.
    data_type: str | None = Field(default=None, max_length=16)

    substances: list["Substance"] = Relationship(
        back_populates="datasets",
        link_model=DatasetSubstanceLink,
    )
    metadatas: list["DatasetMetadata"] = Relationship(back_populates="dataset")

    @property
    def table_name(self) -> str:
        return f"dataset_{self.id}"


# The fields of an EBAS QA block (ebas-io keys), in the order of the NAS header
QA_FIELD_KEYS = (
    "qm_id",
    "qm_desc",
    "qa_date",
    "qa_outcome",
    "qa_bias",
    "qa_variability",
    "qa_doc_name",
    "qa_doc_date",
    "qa_doc_url",
)


class QaBlock(SQLModel, table=True):
    """One QA block of a dataset's NAS header (e.g. "QA1 measure ID: ACTRIS-VOC-1",
    "QA1 date: ..."): a quality assurance measure (intercomparison, audit...) the
    data took part in. The export numbers the global blocks QA1, QA2... by
    `position`.

    Without substance/variable the block is global. With them it belongs to that
    data column, and either overrides a global block for that column (`parent_id`:
    in the NAS file it has the parent's number, and only the fields it changes,
    e.g. the bias of one component), or is an additional block of the column
    (numbered after the global ones). Values are stored as written in the NAS
    header (like `DatasetMetadata`); a field not set is None.
    """

    id: int | None = Field(primary_key=True, default=None)
    dataset_id: int = Field(foreign_key="dataset.id", index=True)
    substance: str | None = Field(default=None, max_length=SUBSTANCES_MAX_LEN)
    variable: str | None = Field(default=None, max_length=64)
    position: int = Field(default=0)
    parent_id: int | None = Field(default=None, foreign_key="qablock.id")
    # TEXT: nine VARCHAR(4096) columns exceed MySQL's 65535-byte row size
    qm_id: str | None = Field(default=None, sa_type=Text)
    qm_desc: str | None = Field(default=None, sa_type=Text)
    qa_date: str | None = Field(default=None, sa_type=Text)
    qa_outcome: str | None = Field(default=None, sa_type=Text)
    qa_bias: str | None = Field(default=None, sa_type=Text)
    qa_variability: str | None = Field(default=None, sa_type=Text)
    qa_doc_name: str | None = Field(default=None, sa_type=Text)
    qa_doc_date: str | None = Field(default=None, sa_type=Text)
    qa_doc_url: str | None = Field(default=None, sa_type=Text)

    def values(self) -> dict[str, str]:
        """The fields that are set, e.g. {"qm_id": "ACTRIS-VOC-1", ...}."""
        return {
            key: getattr(self, key)
            for key in QA_FIELD_KEYS
            if getattr(self, key) is not None
        }


# Dataset.data_type of the datasets of other instruments than gas chromatographs
# (avoca NasDataType.GENERIC)
GENERIC_DATA_TYPE = "generic"
# Substance of the variables of a generic dataset about the instrument (flows,
# temperatures, status...): their flags apply to the whole rows (all substances)
INSTRUMENT_SUBSTANCE = "instrument"


class DatasetVariable(SQLModel, table=True):
    """A NAS variable of a dataset of another instrument than a gas chromatograph
    (`Dataset.data_type` generic), stored as the data column
    "<substance>.<variable>" (see `generic_nas.name_variables`).

    What tells the variable apart in a file, kept to recognise it in the next
    files (their titles may differ) and to write it back: component name,
    characteristics (e.g. wavelength, filter spot), statistics and matrix. Its
    other metadata (detection limit...) is in `DatasetMetadata`.
    """

    __table_args__ = (
        UniqueConstraint(
            "dataset_id", "substance", "variable", name="uq_datasetvariable_column"
        ),
    )

    id: int | None = Field(primary_key=True, default=None)
    dataset_id: int = Field(foreign_key="dataset.id", index=True)
    # Column of the app: substance (e.g. the wavelength "370nm", or the matrix
    # "instrument") and variable (component name, e.g. "equivalent_black_carbon")
    substance: str = Field(max_length=SUBSTANCES_MAX_LEN)
    variable: str = Field(max_length=SUBSTANCES_MAX_LEN)
    # Order of the variable in the last file imported
    position: int = Field(default=0)
    comp_name: str = Field(max_length=128)
    # Title in the last file imported (None if it had none)
    title: str | None = Field(default=None, max_length=SUBSTANCES_MAX_LEN)
    unit: str | None = Field(default=None, max_length=64)
    statistics: str | None = Field(default=None, max_length=64)
    matrix: str | None = Field(default=None, max_length=64)
    # {type: value} as JSON, e.g. {"Wavelength": 370.0, "Location": "filter spot 1"}
    characteristics: str = Field(default="{}", sa_type=Text)


class DatasetMetadata(SQLModel, table=True):
    """One EBAS metadata value of a dataset (see `nas_metadata`).

    Without substance/variable the value is global; with them it applies to that
    data column only (e.g. benzene/conc), overriding the global value.
    """

    id: int | None = Field(primary_key=True, default=None)
    dataset_id: int = Field(foreign_key="dataset.id")
    substance: str | None = Field(default=None, max_length=SUBSTANCES_MAX_LEN)
    variable: str | None = Field(default=None, max_length=64)
    key: str | None = Field(default=None, max_length=128)
    value: str | None = Field(default=None, max_length=METADATA_VALUE_MAX_LEN)

    dataset: "Dataset" = Relationship(back_populates="metadatas")


class Substance(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(
        sa_column=Column(SUBSTANCE_NAME_TYPE, unique=True, nullable=False)
    )

    datasets: list[Dataset] = Relationship(
        back_populates="substances",
        link_model=DatasetSubstanceLink,
    )


class AppUser(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(unique=True, max_length=128)
    password_hash: str = Field(max_length=256)
    is_active: bool = Field(default=True)
    created_at: datetime
    # Incremented when the user signs out: the sessions (cookies) of an older
    # version no longer work (see auth.sessions). NULL (users from before) = 0.
    session_version: int | None = Field(default=0)


class UserRole(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint("user_id", "role", name="UQ_UserRoles_UserId_Role"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="appuser.id")
    role: str = Field(max_length=128)


class StationAccess(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint(
            "user_id", "station_code", name="UQ_StationAccess_UserId_StationCode"
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="appuser.id")
    station_code: str = Field(
        foreign_key="station.code", max_length=STATION_CODE_MAX_LEN
    )
    can_qa: bool = Field(default=False)
    can_import: bool = Field(default=False)
    can_flag: bool = Field(default=False)
    can_delete: bool = Field(default=False)


class QuickStartEntry(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)

    substance_id1: int | None = Field(default=None, foreign_key="substance.id")
    substance_id2: int | None = Field(default=None, foreign_key="substance.id")


class Institution(SQLModel, table=True):
    """An institute (and unit) persons belong to; fields as in EBAS files."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(max_length=256)
    acronym: str | None = Field(default=None, max_length=64)
    unit: str | None = Field(default=None, max_length=256)
    address_line1: str | None = Field(default=None, max_length=256)
    address_line2: str | None = Field(default=None, max_length=256)
    zip: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=128)
    country: str | None = Field(default=None, max_length=128)
    # EBAS laboratory code, e.g. CH01L
    lab_code: str | None = Field(default=None, max_length=16)
    ror_id: str | None = Field(default=None, max_length=64)


class InstitutionAdmin(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint(
            "institution_id", "user_id", name="UQ_InstitutionAdmin_Institution_User"
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    institution_id: int = Field(foreign_key="institution.id")
    user_id: int = Field(foreign_key="appuser.id")


class Person(SQLModel, table=True):
    """A person named in datasets (originator, submitter). May be a user of the app."""

    id: int | None = Field(default=None, primary_key=True)
    first_name: str = Field(max_length=128)
    last_name: str = Field(max_length=128)
    email: str | None = Field(default=None, max_length=256)
    orcid: str | None = Field(default=None, max_length=32)
    institution_id: int | None = Field(default=None, foreign_key="institution.id")
    user_id: int | None = Field(default=None, foreign_key="appuser.id", unique=True)
    # Who created it: can edit it as long as it isn't linked to a user
    created_by_user_id: int | None = Field(default=None, foreign_key="appuser.id")


PERSON_ROLES = ("originator", "submitter")


class DatasetPerson(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    dataset_id: int = Field(foreign_key="dataset.id")
    person_id: int = Field(foreign_key="person.id")
    role: str = Field(max_length=16)
    # Order of the persons of a role in the file
    position: int = Field(default=0)
