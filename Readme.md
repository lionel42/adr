# ADR: Atmospheric Data Refinement

Web application for the quality assurance of atmospheric measurement data. Also known as "QA Tool" or "@voc@".

## Documentation

- [Backend README](backend/README.md): structure, configuration, security
- [Frontend README](frontend/README.md): libraries, structure
- [User guide](docs/user-guide) (also shown on the Help page of the app)
- [Producing files for @voc@](https://avoca.readthedocs.io/en/latest/bindings/index.html)

## Setup for development

Requirements: Python 3.11+, and SQLite (default) or a MySQL/MariaDB server.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
QA_TOOL_DEV=true uvicorn backend.main:app --reload --port 8000
```

Open http://localhost:8000. The database is set with `QA_TOOL_DATABASE_URL` (default:
SQLite `qa_tool.db`); see the [backend configuration](backend/README.md#configuration).

Tests:

```bash
pip install pytest httpx
pytest backend
```

## Deployment with Docker

Docker Compose runs the web application; the database is an existing MySQL/MariaDB
server.

1. Copy `.env.example` to `.env`, set the database connection (`DB_HOST`, `DB_PORT`,
   `DB_NAME`, `DB_USER`, `DB_PASSWORD`) and `QA_TOOL_SECRET_KEY`:
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
2. `docker compose up --build -d`
3. Open http://localhost:8001 (port `QA_TOOL_WEB_PORT` in `.env`).

Stop it with `docker compose down`.

## Management

At first start, the app creates an admin user `admin` with a random password, printed
once in the log:

```bash
docker compose logs web | grep "No active admin"
```

Sign in and change the password on the *Account* page (click your user name). To choose
the credentials instead, set `QA_TOOL_DEFAULT_ADMIN_USERNAME` and
`QA_TOOL_DEFAULT_ADMIN_PASSWORD` before the first start. Restarting the app recreates an
admin if none is active.

Users and their rights per station are managed in *Manage* → *Users* (admins only).

## Project Structure

```
atmospheric-data-refinement/
├── backend/             # FastAPI backend (see backend/README.md)
├── frontend/            # Static web assets (see frontend/README.md)
├── docs/user-guide/     # User guide (Markdown), shown on the Help page
├── docker-compose.yml   # Docker deployment
├── AUTHORS.md
├── LICENSE
└── Readme.md
```

## License

This project is maintained for ACTRIS atmospheric research infrastructure.

Copyright (C) 2018-2026 The ADR Authors (see [AUTHORS.md](AUTHORS.md))

This program is free software: you can redistribute it and/or modify it under the
terms of the GNU Affero General Public License.

If you run a modified version of this application as a network service, the AGPL
requires you to offer its users the corresponding source code.

Third-party libraries bundled in `frontend/lib` remain under their own licenses.
