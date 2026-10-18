"""Safety guard for the opt-in real-PostgreSQL tests. These tests insert and delete rows, so they must only ever run
against a database that is clearly disposable. Returns (dsn, "") when safe, or (None, reason) when the tests must skip.

The guard also refuses a test database that is the same server and database as the application's own DATABASE_URL,
whether that is set in the environment or (as is normal) only in backend/.env. Credentials are compared by identity
only and never appear in a message."""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

_TEST_NAME = re.compile(r"(^|[^a-z])test([^a-z]|$)")  # avx_test, test_db, my-test; NOT latest_data / contest
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def _identity(dsn: str) -> tuple[str, int, str]:
    """(host, port, database); every loopback spelling counts as the same host. Never includes credentials."""
    parts = urlsplit(dsn)
    host = (parts.hostname or "").lower()
    return ("localhost" if host in _LOCAL_HOSTS else host, parts.port or 5432, parts.path.lstrip("/").lower())


def application_database_urls(env_file: Path = _ENV_FILE) -> list[str]:
    """The application's own DATABASE_URL: from the environment AND from backend/.env."""
    urls = [os.environ.get("DATABASE_URL", "").strip()]
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("DATABASE_URL="):
                urls.append(line.split("=", 1)[1].strip().strip("\"'"))
    return [u for u in urls if u]


def is_test_database_url(dsn: str) -> bool:
    """True only for a LOCAL database whose name contains 'test' as a separate word (e.g. avx_test)."""
    parts = urlsplit(dsn)
    return (parts.hostname or "").lower() in _LOCAL_HOSTS and bool(_TEST_NAME.search(parts.path.lstrip("/").lower()))


def safe_test_database(env_file: Path = _ENV_FILE) -> tuple[str | None, str]:
    dsn = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not dsn:
        return None, "set TEST_DATABASE_URL to a disposable PostgreSQL+pgvector database to run"
    parts = urlsplit(dsn)
    name = parts.path.lstrip("/").lower()
    if not _TEST_NAME.search(name):
        return None, "refusing: the database name must contain 'test' as a separate word (e.g. avx_test)"
    if (parts.hostname or "").lower() not in _LOCAL_HOSTS and os.environ.get("TEST_DATABASE_ALLOW_REMOTE") != "1":
        return None, "refusing: remote host (set TEST_DATABASE_ALLOW_REMOTE=1 only for a disposable remote test database)"
    if any(_identity(dsn) == _identity(app_url) for app_url in application_database_urls(env_file)):
        return None, "refusing: TEST_DATABASE_URL is the same server and database as DATABASE_URL (the app's own database)"
    return dsn, ""
