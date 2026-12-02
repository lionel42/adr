# Backend (FastAPI)

The FastAPI application of the QA tool. It serves the pages (Jinja2 templates in
`templates/`), the static frontend files from `../frontend/`, and the JSON endpoints used
by the frontend JavaScript.

Setup, Docker deployment and the first admin are described in the main
[Readme](../Readme.md).

Databases: SQLite (default) or MySQL/MariaDB, through SQLAlchemy/SQLModel.

## Structure

- `main.py`: app setup (startup, middleware, static files, routers)
- `web.py`: helpers shared by the routes (access checks, JSON responses, templates)
- `routers/`: the routes
  - `auth.py`: `/Authenticate/*` (sign-in, account, passwords, user changes) and the
    Users tab (`/Manage/Users`)
  - `pages.py`: `/`, `/Home/*` and the tool pages (`/QATool`, `/Import`, ...), the
    Manage tabs (`/Manage`, `/Manage/People`, `/Manage/Institutions`, `/Manage/Stations`)
  - `qatool.py`: `/QATool/*`, `/QuickStart/*` (data, flags, comments)
  - `imports.py`: `/Import/*` (CSV and NAS import)
  - `export.py`: `/ExportData/*` (CSV and NAS export)
  - `manage.py`: `/Manage/*` (delete and lock datasets, dataset metadata)
  - `people.py`: `/People/*` (JSON endpoints for persons and institutions)
- `auth/`: authentication and authorization
  - `passwords.py`: hashing and checking passwords
  - `permissions.py`: the admin role, the rights on stations, checks of a user's rights
  - `users.py`: user accounts (default admin, creating users, passwords, rights)
  - `sessions.py`: signing in and out, the session cookie, the signed-in user
- `csrf.py`: rejecting cross-site requests
- `login_throttle.py`: limit of failed sign-ins
- `stations.py`: stations, and the default rights of users on new stations
- `quickstart.py`: QuickStart substance pairs
- `dataset_storage.py`: the per-dataset tables (`dataset_{id}`, `flags_{id}`,
  `comments_{id}`)
- `nas_metadata.py`: EBAS metadata fields and values (from ebas-io), reading them
  from and writing them to NAS files
- `people.py`: persons and institutions (rights, EBAS person and organization data)
- `models.py`: the fixed tables (SQLModel)
- `db.py`, `config.py`: database connection and settings, schema upgrade at startup
- `tests/`: pytest tests

## Run

From the repository root:

```bash
QA_TOOL_DEV=true uvicorn backend.main:app --reload --port 8000
```

`QA_TOOL_DEV=true` accepts running without `QA_TOOL_SECRET_KEY` (development only).

Open http://localhost:8000.

## Tests

From the repository root:

```bash
pip install pytest httpx
pytest backend
```

The tests use an in-memory SQLite database.

## Configuration

Environment variables (Docker Compose reads them from `.env`):

- `QA_TOOL_DATABASE_URL`: database URL. Default: SQLite database `qa_tool.db` in the
  repository root. MySQL/MariaDB: `mysql+pymysql://user:password@host:3306/dbname`
- `QA_TOOL_SECRET_KEY`: signs the session cookies; a long random value. Required: the app
  doesn't start without it (or with a placeholder), unless `QA_TOOL_DEV=true`
- `QA_TOOL_DEV` (default `false`): development; accepts the missing secret key
- `QA_TOOL_HTTPS_ONLY` (default `true`): only send the session cookie over HTTPS (named
  `__Host-session`, and HSTS sent); set `false` to test over plain HTTP from another machine
- `QA_TOOL_MAX_UPLOAD_MB` (default `100`): largest accepted import file; larger uploads are
  rejected before they are received
- `QA_TOOL_MAX_REQUEST_MB` (default `4`): largest accepted body of the other requests
  (forms, JSON); reading stops there, also without `Content-Length`
- `QA_TOOL_DEFAULT_ADMIN_USERNAME` (default `admin`): admin user created at start-up when
  there is no active admin
- `QA_TOOL_DEFAULT_ADMIN_PASSWORD`: its password; if not set, a random one is generated and
  printed in the log. At least 10 characters (unless `QA_TOOL_DEV=true`): with a shorter
  one, no admin is created and an error is logged
- `QA_TOOL_SOURCE_URL`: address of the source code, linked in the footer of every page
  (default `DEFAULT_SOURCE_URL` in `config.py`). Set it when running a modified
  version: the AGPL requires offering its source code to the users
- `QA_TOOL_QUICKSTART_DEFAULTS_PATH`: QuickStart substance pairs, added at every start
  when missing and both substances exist (default `quickstart_defaults.yaml` in this
  folder)

Behind a reverse proxy (e.g. nginx), its own upload limit (`client_max_body_size`) must
be at least `QA_TOOL_MAX_UPLOAD_MB`, and `FORWARDED_ALLOW_IPS` (in `.env` with Docker
Compose) must be set to the proxy's address so the sign-in limits see the client
addresses.

## Database schema

- Fixed tables (SQLModel, `models.py`): datasets, users, stations, substances, persons,
  institutions, dataset metadata... Columns added to these models later are added to
  existing databases at startup (`upgrade_schema` in `db.py`, nullable columns only).
- Dynamic per-dataset tables (SQLAlchemy Core, `dataset_storage.py`):
  - `dataset_{id}`: time-series data rows
  - `flags_{id}`: data quality flags (with range support)
  - `comments_{id}`: user comments (with range support)

## Security

### Default admin

An admin is created at startup only when the database has no active admin: renaming or
deleting `admin` is safe. If a user named `QA_TOOL_DEFAULT_ADMIN_USERNAME` already
exists, it is not made admin (an error is logged); choose an unused name.

### Passwords

Hashed with PBKDF2-SHA256, 600,000 iterations (`auth/passwords.py`). Older hashes
(210,000 iterations) still work and are replaced at the user's next sign-in (which signs
out their other sessions once). To strengthen hashing later, raise `ITERATIONS`.

### Secret key

`QA_TOOL_SECRET_KEY` signs the session cookies: anyone who knows it can act as any user
without a password. The app refuses to start without it or with a placeholder
(`replace-this-in-production`, `change-this-secret`) unless `QA_TOOL_DEV=true`, and
warns if it is shorter than 32 characters. Changing it signs everyone out.

### Sessions and cookies

- A session lasts 12 hours, 30 days with *Remember me*.
- Permissions are read from the database on every request: changes apply immediately.
- Changing a password signs that user out everywhere else.
- Session and device cookies are HTTPS-only (`__Host-` names). Browsers allow
  `http://localhost`; to test over plain HTTP from another address set
  `QA_TOOL_HTTPS_ONLY=false` (never in production).

### Failed sign-ins

`login_throttle.py`:

- 5 failures for a user name from one address: locked 1 minute, then 15 minutes after
  each further 5. A success or an hour without failures resets it.
- 30 failures from one address: attempts must be 10 s apart.
- 20 failures for one user name: attempts must be 30 s apart.
- A device cookie (signed, 180 days, per user name) set at each successful sign-in
  exempts that browser from the last two limits; its own failures are counted
  separately.
- IPv6 addresses count per /64. Counts are in memory (per process, max 100,000).
- At most 4 passwords are checked at once (else 503). User names over 64 characters and
  passwords over 1024 are refused unchecked.

### Cross-site requests (CSRF)

Requests other than GET are rejected with 403 unless the browser says they come from the
app's own pages (`Sec-Fetch-Site`, else `Origin` / `Referer`); see `csrf.py`.
State-changing actions must never be GET requests. If a reverse proxy changes the `Host`
header, list the public address(es) in `QA_TOOL_TRUSTED_ORIGINS`
(e.g. `https://qa.example.org`).

### Access rules of routes

Every route declares who may call it with a dependency from `web.py`:
`api_user(permission)` / `api_admin` for JSON endpoints (401/403), `page_user` /
`page_admin` for pages (redirect to sign-in / access denied), or `public`.
`tests/test_route_access.py` fails for a route without one. These dependencies check the
right on *some* station: routes working on a dataset or station still check that one.

```python
def my_route(station: str, user: CurrentUser = Depends(api_user(PERM_QA))):
    if not user.can(PERM_IMPORT, station):  # False for an empty station
        raise HTTPException(status_code=403)
    ...  # also: user.id, user.username, user.is_admin, user.can_on_any_station(PERM_FLAG)
```

Rights per station: QA (view, export, comment), Import, Flag, Delete (delete/lock
datasets, delete anyone's flags and comments); admins have all rights. Deleting a comment
is recorded in the server log.
