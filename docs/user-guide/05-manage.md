# Manage

**Manage** has a tab each for the datasets, people, institutions and stations, and for
administrators, the users. Everyone signed in can see them; what you can't change is
read-only, with a note on the right needed and the administrators to contact.

## Datasets

Choose a dataset to see its station, start and revision dates, import date, whether it
is locked, and your rights on its station. The buttons:

- **Metadata (NAS)**: opens the metadata of the dataset (below).
- **Lock dataset / Unlock dataset**: a locked dataset can't be changed: no new or
  deleted flags and comments, no update by an import, no metadata edits, no deletion.
  Lock a dataset e.g. once it is submitted to EBAS. Needs the **Delete** right.
- **Delete dataset**: deletes the dataset with its flags and comments. **This can't be
  undone.** Needs the **Delete** right; a locked dataset must be unlocked first.

## Dataset metadata

The metadata of a dataset is written in the header of its NAS files. Field names and
value formats are those of EBAS. Fields marked with `*` are needed for a NAS file.
Editing needs the **Import** right on the station, and the dataset must be unlocked.

- **Persons and organization**: the organization, originators and submitters, chosen
  among the persons and institutions of the **People** and **Institutions** tabs. Without
  organization, the institution of the station is used.
- **Station metadata**: shown read-only, edited for the station (**Stations** tab).
- **Global metadata**: the fields for the whole dataset. Choose a field in the list and
  click **+** to add it. **Add all required fields** adds the fields a NAS file still
  needs.
- **Metadata of single columns**: a value for one data column, replacing the global
  value for it, e.g. a detection limit for `benzene / conc`.
- **QA blocks**: the quality assurance measures the data took part in (an
  intercomparison, an audit...), written as QA1, QA2... in the NAS file. **Add QA
  block** adds one, for the whole dataset or for one column. The measure ID comes
  from EBAS's list, and EBAS checks the date against the measure. A block of a column
  can **override** a global block for that column: fill in only what differs, e.g.
  the bias of `ethane / conc` in QA1. A NAS import adds the file's blocks; a block
  with the same measure ID as one already there is updated instead.
- **Copy** takes the metadata of another dataset of the station, e.g. for a CSV import,
  which has no metadata. Check it, then save.
- **Save** checks the values with the EBAS tools: e.g. `74m` is stored as `74.0 m`, an
  invalid latitude is refused.

Many fields only accept the values of EBAS's reference lists (instrument type, matrix,
laboratory codes, standard method...). Clicking such a field shows the accepted
values, filtered while you type, with their explanation where EBAS has one. Other
values can still be typed, and are checked when saving.

Filled in automatically: the station code, start and revision dates, period,
resolution and component (from the data), the platform code (from an EBAS station code
like `CH0001G`), and the laboratory code (from the organization, if not set).

## People

The persons named in NAS files, as originators and submitters.

- **My details**: your own name, email, ORCID and institution, linked to your account.
  Add them to be named in the datasets you produce.
- **Add person**: typing an ORCID fills in the name, public email and current employer
  from orcid.org. An employer that is not in the list can be created from there with
  **New institution**.

You can edit your own details, the persons you added, and the persons of the
institutions you are an admin of. The details of a person with an account (their
**My details**) can only be edited by that person and the administrators.

## Institutions

The institutions of the persons, and the organizations of the datasets in NAS files.

- **Add institution**: search the Research Organization Registry (ROR) by name or ROR
  id to fill in the form. The **EBAS lab code** field suggests the EBAS laboratories;
  choosing one fills in the institution.
- The creator of an institution is its admin, and can add other admins. Admins of an
  institution can edit it and its persons (except the details of persons with an
  account).

Persons and institutions used in datasets or by stations can't be deleted.

## Stations

The stations and the institution each belongs to. The institution of a station is the
organization of its datasets in NAS files, unless a dataset has its own.

- Administrators add stations and assign their institution.
- **Metadata**: the station fields of the NAS files (name, GAW id, coordinates,
  altitude, land use...), the same for all datasets of the station. Needs the **Import**
  right on the station. **Fill from EBAS** takes the values of the EBAS station list, to
  check and save.

## Users (administrators)

Administrators create users, set their station rights (QA, Import, Flag, Delete, per
station), reset passwords and set the admin status. Changes of rights apply at once,
without the user signing in again. Passwords have at least 10 characters. Resetting a
password signs the user out everywhere.

Every user gets the QA right on a new station. To remove someone's access, click
**Deactivate** next to them in the list of users: they are signed out and can't sign in
any more. Their rights are kept, so **Reactivate** gives them back their access.
