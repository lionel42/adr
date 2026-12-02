# Empa.QAtool

A tool used for quality assurance for EBAS data.
It features plotting of data (time series and scatter plots), flagging and commenting of data, importing and exporting
of data and configurable users / permissions.

This repository holds the web application for displaying and managing atmospheric measurement data.

## History 

The program was initially developed by Tino Leuenberger who worked for Empa.
The application has been migrated from C# ASP.NET Core to Python FastAPI.

## Tech Stack

The web app uses **Python** with **FastAPI** for the backend, providing **JSON endpoints**. The frontend uses vanilla **JavaScript** with jQuery and modern charting libraries to visualize the data.

The frontend uses:

-   jQuery
-   jQuery UI
-   Bootstrap 5.3 (also its dark mode)
-   Chart.js (graphs; with the zoom plugin, hammer.js, the luxon date adapter and
    chartjs-chart-boxplot for violin and box plots)
-   pikaday (date picker)
-   Bootstrap Icons (icons)

All frontend libraries are served by the app (`frontend/lib`), none from an external site.

## Architecture

### Backend (Python FastAPI)
- Located in the `backend/` folder
- Uses SQLAlchemy/SQLModel for database operations
- Supports SQLite (default) and MySQL/MariaDB
- Per-dataset storage with dynamic tables for flags and comments
- Range support for flags and comments

### Frontend
- Located in the `frontend/` folder
- Static HTML/CSS/JavaScript served by FastAPI
- Charts rendered with Chart.js
- Responsive Bootstrap UI, with a dark mode (settings menu: automatic, light or dark)

## Development Environment

For development, your system needs:

-   Python 3.11 or higher
-   SQLite (included with Python) or MySQL/MariaDB server
-   Git
-   A text editor or IDE (VSCode, PyCharm, Vim, etc.)

### Setup

1. Clone the repository
2. Create a Python virtual environment (in `.venv`: `.env` is the configuration file
   used by Docker Compose):
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Linux/Mac
   # or
   .venv\Scripts\activate  # Windows
   ```
3. Install dependencies:
   ```bash
   pip install -r backend/requirements.txt
   ```
4. Configure the database connection in environment variables (optional):
   ```bash
   export QA_TOOL_DATABASE_URL="sqlite:///./qa_tool.db"
   # or for MySQL:
   # export QA_TOOL_DATABASE_URL="mysql+pymysql://user:password@localhost/dbname"
   ```
5. Run the development server (`QA_TOOL_DEV=true` accepts the placeholder secret key,
   see [Secret key](#secret-key)):
   ```bash
   QA_TOOL_DEV=true uvicorn backend.main:app --reload --port 8000
   ```
6. Access the application at http://localhost:8000

### Tests

```bash
pip install pytest httpx
pytest backend
```

## Deployment with Docker

Docker Compose runs the web application; the database is an existing MySQL/MariaDB
server.

1. Copy `.env.example` to `.env` and set the database connection (`DB_HOST`, `DB_PORT`,
   `DB_NAME`, `DB_USER`, `DB_PASSWORD`) and `QA_TOOL_SECRET_KEY` (see below).
2. Start it:
   ```bash
   docker compose up --build -d
   ```
3. Open http://localhost:8001 (the port is `QA_TOOL_WEB_PORT` in `.env`; inside the
   container the app listens on 8000).

Stop it with `docker compose down`.

## Database Schema

The application uses a hybrid approach:
- Fixed tables (SQLModel): Datasets, Users, Stations, Substances, Persons,
  Institutions, dataset metadata, etc. Columns added to these models later are added
  to existing databases at startup (`upgrade_schema` in `db.py`, nullable columns only).
- Dynamic per-dataset tables (SQLAlchemy Core):
  - `dataset_{id}`: Stores time-series data rows
  - `flags_{id}`: Stores data quality flags (with range support)
  - `comments_{id}`: Stores user comments (with range support)

## User Management

The first time the application starts, it creates an admin user `admin` with a random
password, which it prints once in the log, e.g. with Docker Compose:
```bash
docker compose logs web | grep "No active admin"
```
Sign in with it, click your user name at the top right to open the *Account* page, and
use *Change password*.

Alternatively, set the initial admin credentials before the first start:
```bash
export QA_TOOL_DEFAULT_ADMIN_USERNAME="youradmin"
export QA_TOOL_DEFAULT_ADMIN_PASSWORD="yourpassword"
```

An admin is created only when the database has no active admin at all: renaming or
deleting the `admin` user is safe, it is not recreated. To recover when all admins are
deactivated or deleted, restart the application: it creates a new admin with these
settings. If a user with that name already exists, it is not made admin (an error is
logged instead); set `QA_TOOL_DEFAULT_ADMIN_USERNAME` to an unused name.

### Passwords

Passwords are stored hashed with PBKDF2-SHA256, 600,000 iterations (`backend/auth/passwords.py`).
Hashes from older versions (210,000 iterations) still work and are replaced at the user's
next sign-in; this signs out that user's other sessions once, like a password change.
To make hashing stronger later, raise `ITERATIONS`: users are upgraded the same way.

### Secret key

Also set `QA_TOOL_SECRET_KEY` to a long random value in production. It signs the session
cookies: anyone who knows the key can create a valid cookie and act as any user, including
an admin, **without knowing a password** — so changing the admin password does not protect
against the default key. The app refuses to start without it, or with a placeholder
(`replace-this-in-production`, or `change-this-secret` from `.env.example`), unless
`QA_TOOL_DEV=true` (development only). A key shorter than 32 characters gives a warning
at start: generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

Generate a key with:
```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```
Changing the key signs everyone out.

### Station rights

Rights are given per station (admins have all rights on every station):

| Right | Allows |
| --- | --- |
| QA | viewing and exporting the station's data, adding comments |
| Import | importing datasets |
| Flag | setting flags; deleting one's own flags and comments |
| Delete | deleting and locking datasets; deleting anyone's flags and comments |

Deleting a flag adds a comment "Flag … removed" to the point. Deleting a comment is
recorded in the server log (who, when, and the comment's text).

### Sessions

- Without *Remember me* a session lasts 12 hours, with it 30 days.
- Permissions are read from the database on every request: changing a user's rights or
  admin status applies immediately, without the user signing in again.
- Changing a password (by the user or an admin reset) signs that user out everywhere else.

### HTTPS-only cookie

By default the session and device cookies are only sent over HTTPS (`__Host-` names). Browsers make an exception for
`http://localhost` / `http://127.0.0.1`, so local development works as is. To test over plain
HTTP from another address (e.g. `http://<server-ip>:8001`), disable it:
```bash
export QA_TOOL_HTTPS_ONLY=false
```
Never disable it in production.

### Failed sign-ins

After 5 failed sign-ins for the same user name from the same address, sign-in is refused
for 1 minute; after 5 more, for 15 minutes, and again after every further 5. A successful
sign-in, or an hour without failures, resets the count.

Two more limits only slow attempts down, so they never lock anyone out for long:
- after 30 failures from one address (whatever the user names), attempts from it must be
  10 seconds apart;
- after 20 failures for one user name (from any address), attempts on it must be 30
  seconds apart; the user's successful sign-in resets this.

Someone failing on purpose with a user's name can keep these up. A browser where the user
signed in before is not slowed down by them: each successful sign-in sets a device cookie
(signed, 180 days, for that user name only), and attempts with it only count on their own,
locked like a user name and address (5 failures: 1 minute, then 15). It only lifts the
limits: the password is still needed. A sign-in with it doesn't reset the count of the user
name, so the others failing on it stay slowed down.

IPv6 addresses count per /64 network. The counts are kept in memory (per server process,
reset on restart, at most 100 000 of them); locks and slow-downs are logged. At most 4
passwords are checked at a time: beyond that, sign-in answers "busy, try again" (503),
so floods of sign-ins can't take all the server's CPU. User names over 64 characters and
passwords over 1024 are refused without being checked.

Behind a reverse proxy, uvicorn sees the proxy's address unless it trusts the proxy's
`X-Forwarded-For` header: set `FORWARDED_ALLOW_IPS` (in `.env` with Docker Compose) to
the proxy's address as the app sees it. Otherwise the limit applies per user name only,
and anyone can lock a user out by failing on purpose.

### Cross-site requests (CSRF)

Requests that change something (anything but GET) are rejected with 403 unless the
browser says they come from the app's own pages (`Sec-Fetch-Site`, else `Origin` /
`Referer`); see `backend/csrf.py`. State-changing actions must therefore never be GET
requests.

If a reverse proxy changes the `Host` header the app sees, older browsers without
`Sec-Fetch-Site` are rejected; list the public address(es) then:
```bash
export QA_TOOL_TRUSTED_ORIGINS="https://qa.example.org"
```

### Access rules of routes

Every route declares who may call it with a dependency from `backend/web.py`:
`api_user(permission)` / `api_admin` for JSON endpoints (401/403), `page_user` /
`page_admin` for pages (redirect to sign-in / access denied), or `public`.
`backend/tests/test_route_access.py` fails for a route without one, and lists the public
routes. These dependencies check the right on *some* station: routes working on a
dataset or station still check the right on that one.

The dependencies return the signed-in user as a `CurrentUser` (`backend/auth/permissions.py`),
loaded from the database on every request:
```python
def my_route(station: str, user: CurrentUser = Depends(api_user(PERM_QA))):
    if not user.can(PERM_IMPORT, station):  # this station; False for an empty one
        raise HTTPException(status_code=403)
    ...  # also: user.id, user.username, user.is_admin, user.can_on_any_station(PERM_FLAG)
```

Users are managed in *Manage* → *Users* (admins only).

## CSV files

CSV files must be UTF-8 encoded (Excel: *CSV UTF-8*). Lines before the header line
(starting with `Start`) are ignored.

Import files (CSV and NAS) may be at most 100 MB; change it with `QA_TOOL_MAX_UPLOAD_MB`.
If a reverse proxy (e.g. nginx) is in front of the app, its own limit
(`client_max_body_size`) must be at least as large.

## Substance names

Substance names in imported files must not contain an underscore (`_`), a semicolon (`;`)
or a backtick (`` ` ``); such files are rejected. Use e.g. `n-butane` instead of `n_butane`.

## Plotting other variables than concentrations

Besides concentrations, datasets can hold other values per substance, e.g. a NAS
level 0 file has peak areas, retention times, peak widths and calibration
concentrations. In the QA tool, the *Variable* column of each time series chooses what
is plotted (concentration by default; the first variable when a substance has none).
To compare variables, add a row with the same substance and another variable:

- In the stack plot, different variables get separate y-axes (a concentration and a
  peak area can't share one); *Separate y-axis per substance* splits them further.
- The scatter plot can plot two variables against each other (e.g. area vs
  concentration of the same substance).
- Flags and comments belong to the sample (substance and time), so they are the same
  for all its variables; selecting a point selects it on every plot.
- The precision and accuracy plot uses the concentration rows only.
- The *Distribution* plot shows how the values of each time series are distributed,
  as violins or box plots (toggle in its toolbar; the tooltip gives min, quartiles,
  median, mean and max). It follows the same options as the stack plot: y-axes per
  variable (or per substance) and the flag filter. Uses chartjs-chart-boxplot
  (`frontend/lib/chartjs`).
- The distribution plot can split each time series in periods, shown next to each
  other with their number of values (n): *Latest year vs earlier* (the latest year in
  the plotted data), or *At date...* (before / from a chosen date, by default 1 January
  of the latest year). With *Same year overlay* on, it is split per year instead, and
  the split choice is disabled.

The selection is remembered (in the browser's local storage), and links can preselect variables:
`/QATool?preselectDatasets=1@benzene;1@benzene&preselectVariables=area;rt`.

## Flags in CSV files

A value can carry several flags. In the `<substance>-Flag` column of the CSV import and
export, the 3-digit EBAS flag codes are written next to each other:

| Flag cell | Meaning |
| --- | --- |
| `000` or empty | no flag |
| `147` | flag 147 |
| `147559` | flags 147 and 559 |
| `147559999` | flags 147, 559 and 999 |

- Exported values flagged 900 or 999 are written as 9s (e.g. `9999`). On import, such
  values are treated as missing.
- An empty value gets the flag 999.
- Flagging a point "000 - Valid" in the QA tool does not add a flag to the export.
- Import still accepts the older format with one flag divided by 1000 (`0.147`, or
  `1.147`).

The CSV export contains every flag of a value, including flags set for all substances
and flags set on a date range.

The flag format is implemented in avoca (`avoca.bindings.qa_tool`, `ebas_flags=True`).

## NAS files and metadata

A NAS file has a header with metadata (station, instrument, method, persons...). The
metadata of a dataset is edited on its metadata page (Manage → Datasets → *Metadata (NAS)*), with
the field names and value formats of EBAS (from the `ebas-io` package):

- Global values, and values for a single data column (e.g. a detection limit for
  `benzene / conc`) replacing the global value for that column.
- Values are checked with ebas-io when saving (e.g. `74m` is stored as `74.0 m`, an
  invalid latitude is refused).
- *Add all required fields* adds the fields a NAS file still needs. The NAS export warns
  about missing fields (the file can still be exported, but EBAS tools can't read it).
- *Copy* takes the metadata of another dataset of the station (e.g. for a CSV import,
  which has no metadata), to check and save.
- Editing needs the import right on the station, and the dataset must be unlocked.

Filled in automatically: the station code, start and revision dates (from the dataset),
period, resolution and component (computed by ebas-io from the data), the platform code
(from an EBAS station code like `CH0001G`), and the laboratory code (from the
organization, if not set).

A NAS import stores the file's metadata, flags (all EBAS flags, also those avoca doesn't
know), persons and organization. Importing a file again replaces the metadata. Importing a
NAS file, exporting it and reading it back with ebas-io gives the same data, flags and
metadata (see `backend/tests/test_nas_metadata.py`).

### EBAS reference lists

ebas-io ships EBAS's reference lists ("master data") and accepts only their values for
many fields (instrument type, matrix, lab codes, inlet type, standard method...). The
metadata pages suggest these values in a dropdown, shown on click (also when the field is
empty) and filtered while typing; other values can still be typed, and are checked when
saving. Standard method, medium and sensor type are suggested for the instrument type
entered; calibration scale and absorption cross section for the dataset's components.
Station setting, land use and GAW type suggest the values used by EBAS stations.
Where EBAS explains a value (e.g. `online_crds`: Cavity ringdown spectrometry, or a
laboratory's name), the explanation is shown under it, and typing also searches it.

- Station metadata: *Fill from EBAS* takes the values of the EBAS station list
  (1500+ stations: name, coordinates, GAW id...), to check and save.
- Institutions: the EBAS lab code field suggests the EBAS laboratories; choosing one
  fills in the institution.

The lists are those of the installed ebas-io version (`backend/ebas_masterdata.py`).

### People and institutions

Originators, submitters and the organization of a NAS file are persons and institutions
managed in the *Manage* tabs *People* and *Institutions*:

- Each user can add their own details (*My details*), linked to their account.
- Typing an ORCID in the person form fills it in from orcid.org (name, public email,
  current employer). An employer that is not in the list can be created from there.
- The institution form can be filled in from the Research Organization Registry
  (ror.org), by name or ROR id.
- A NAS import adds the persons and institutions of the file (persons are matched by
  email, else by name; existing ones are not changed).

| Who | Can edit |
| --- | --- |
| A user | their own details; persons they added that are not linked to a user |
| Institution admin | the institution and its persons (the creator of an institution is its admin and can add other admins) |
| App admin | everything |

Persons and institutions used in datasets (or by stations) can't be deleted.

### Manage tabs and stations

*Manage* has the tabs Datasets, People, Institutions and Stations, for every signed-in
user, and Users for admins. What a user can't change is marked read-only, with the right needed and the
administrators to contact (with name and email when they entered their details).

A station belongs to an institution (set by admins in the Stations tab, where stations
are also added). It is the organization of the station's datasets in NAS files, unless a
dataset has its own.

The station fields of the NAS header (`Station …` and the platform code: name, GAW id,
land use, latitude, longitude, altitude...) are station metadata, edited per station
(Stations tab → *Metadata*, needs the Import right on the station) and written in the NAS
files of all its datasets. The dataset metadata page shows them read-only. A NAS import
fills in station values that are not set yet; it doesn't overwrite edited ones.

## Documentation

For further reading:
 - [Backend README](backend/README.md)
 - [User guide](docs/user-guide) (also shown on the Help page of the app, one tab per file).
   As PDF: `pandoc docs/user-guide/*.md -o user-guide.pdf`
 - [Producing files for @voc@](https://avoca.readthedocs.io/en/latest/bindings/index.html)

## Project Structure

```
avoca_webapp/
├── backend/              # FastAPI backend
│   ├── readme.md          # Backend README
│   ├── ...               # Python modules and packages (check backend/readme.md for details)
├── frontend/            # Static web assets
│   ├── css/            # Stylesheets
│   ├── js/             # JavaScript modules
│   ├── lib/            # Third-party libraries
│   └── images/         # Images and icons
├── docs/user-guide/     # User guide (Markdown), shown on the Help page
├── docker-compose.yml   # Docker deployment config
├── .gitignore          # Git ignore rules
└── Readme.md           # This file
```

## License

This project is maintained for ACTRIS atmospheric research infrastructure.


 