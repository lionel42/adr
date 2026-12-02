from pathlib import Path
import os
import warnings

# Placeholder secret keys (default, .env.example): anyone can sign cookies with them
PLACEHOLDER_SECRET_KEYS = {"", "replace-this-in-production", "change-this-secret"}
# A shorter key may be guessable (e.g. a word), and then every session cookie
# forged with it: warned about at start
MIN_SECRET_KEY_LENGTH = 32
# Where the source code is published: the only place the address is written in the
# code. A deployment (e.g. of a fork) sets its own with QA_TOOL_SOURCE_URL.
DEFAULT_SOURCE_URL = "https://github.com/lionel42/adr"


class Settings:
    def __init__(self) -> None:
        self.repo_root = Path(__file__).resolve().parent.parent
        self.frontend_root = self.repo_root / "frontend"
        self.wwwroot = self.frontend_root
        self.templates_dir = Path(__file__).resolve().parent / "templates"

        self.sqlalchemy_database_url = os.getenv("QA_TOOL_DATABASE_URL", None)
        if self.sqlalchemy_database_url is None:

            default_db_path = (self.repo_root / "qa_tool.db").resolve()
            warnings.warn(
                f"QA_TOOL_DATABASE_URL not set, using default SQLite database at {default_db_path}"
            )
            self.sqlalchemy_database_url = f"sqlite:///{default_db_path}"

        self.start_page_content_path = self.repo_root / "StartPageContent.html"
        # Markdown files of the user guide, shown as the tabs of the help page
        self.user_guide_dir = self.repo_root / "docs" / "user-guide"
        # Linked in the footer of every page (the AGPL asks to offer the source code to
        # the users of the network service)
        self.source_url = os.getenv("QA_TOOL_SOURCE_URL", "").strip() or DEFAULT_SOURCE_URL
        self.quickstart_defaults_path = Path(
            os.getenv(
                "QA_TOOL_QUICKSTART_DEFAULTS_PATH",
                str(Path(__file__).resolve().parent / "quickstart_defaults.yaml"),
            )
        )

        # Development (QA_TOOL_DEV=true): a placeholder secret key is accepted
        self.dev = os.getenv("QA_TOOL_DEV", "").strip().lower() in ("1", "true", "yes", "on")
        self.secret_key = os.getenv("QA_TOOL_SECRET_KEY", "replace-this-in-production")
        if self.secret_key.strip() in PLACEHOLDER_SECRET_KEYS:
            if not self.dev:
                raise RuntimeError(
                    "QA_TOOL_SECRET_KEY is not set (or is a placeholder): anyone could "
                    "sign in as any user. Set it to a long random value, e.g. from "
                    "python -c \"import secrets; print(secrets.token_urlsafe(32))\", "
                    "or set QA_TOOL_DEV=true for development."
                )
            warnings.warn("QA_TOOL_SECRET_KEY not set: only for development (QA_TOOL_DEV)")
        elif len(self.secret_key.strip()) < MIN_SECRET_KEY_LENGTH and not self.dev:
            warnings.warn(
                f"QA_TOOL_SECRET_KEY has fewer than {MIN_SECRET_KEY_LENGTH} "
                "characters: unless it is random, it could be guessed and session "
                "cookies forged. Generate one with "
                "python -c \"import secrets; print(secrets.token_urlsafe(32))\"."
            )
        # Only send the session cookie over HTTPS. Set QA_TOOL_HTTPS_ONLY=false to
        # test over plain HTTP (http://localhost works in most browsers anyway).
        self.https_only = os.getenv("QA_TOOL_HTTPS_ONLY", "true").strip().lower() not in (
            "0",
            "false",
            "no",
            "off",
        )
        # Other origins allowed to send state-changing requests (see csrf.py), comma
        # separated, e.g. "https://qa.example.org". Only needed when a reverse proxy
        # changes the Host header the app sees.
        self.trusted_origins = [
            origin.strip()
            for origin in os.getenv("QA_TOOL_TRUSTED_ORIGINS", "").split(",")
            if origin.strip()
        ]
        # Largest accepted import file
        self.max_upload_mb = int(os.getenv("QA_TOOL_MAX_UPLOAD_MB", "100"))
        # Largest accepted body of the other requests (forms, JSON)
        self.max_request_mb = int(os.getenv("QA_TOOL_MAX_REQUEST_MB", "4"))
        self.default_admin_username = os.getenv(
            "QA_TOOL_DEFAULT_ADMIN_USERNAME", "admin"
        )
        # Without one, a random password is generated and logged
        self.default_admin_password = os.getenv("QA_TOOL_DEFAULT_ADMIN_PASSWORD", "")

    def cookie_name(self, name: str) -> str:
        """The name of a cookie the server sets (with Secure when `https_only`).

        Over HTTPS, prefixed with __Host-: browsers only accept it from this host
        over HTTPS, without Domain and with path /, so a sibling subdomain can't
        set it (e.g. plant a session of its own). The prefix requires the Secure
        flag, i.e. HTTPS: the plain name over plain HTTP."""
        return f"__Host-{name}" if self.https_only else name


settings = Settings()
