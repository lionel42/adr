# Backend (FastAPI)

The FastAPI application of the QA tool. It serves the pages (Jinja2 templates in
`templates/`), the static frontend files from `../frontend/`, and the JSON endpoints used
by the frontend JavaScript.

Setup, Docker deployment and user management are described in the main
[Readme](../Readme.md).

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
- `QA_TOOL_QUICKSTART_DEFAULTS_PATH`: QuickStart substance pairs, added at every start
  when missing and both substances exist (default `quickstart_defaults.yaml` in this
  folder)
