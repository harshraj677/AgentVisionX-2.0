"""Offline tests (no database needed) for the safeguards that keep the test suite away from the application database."""
import asyncio

import pytest

from app.documents.store import PostgresDocumentStore
from tests.pg_guard import application_database_urls, is_test_database_url, safe_test_database

APP_URL = "postgresql://postgres:s3cret-app-pw@127.0.0.1:5432/agentvision"


def test_the_store_refuses_to_open_a_connection_to_a_database_that_is_not_a_test_database():
    for dsn in (APP_URL, "postgresql://u:p@db.prod.example.com:5432/avx_test", "postgresql://u:p@localhost:5432/postgres"):
        store = PostgresDocumentStore(dsn)
        with pytest.raises(RuntimeError, match="refused"):
            store._get_pool()
        with pytest.raises(RuntimeError, match="refused"):
            asyncio.run(store.ping())
        assert store._pool is None  # nothing was opened


def test_the_refusal_message_never_contains_credentials_or_the_connection_string():
    with pytest.raises(RuntimeError) as err:
        PostgresDocumentStore(APP_URL)._get_pool()
    text = str(err.value)
    assert "s3cret" not in text and "agentvision" not in text and "postgresql://" not in text


def test_unconfigured_use_is_unaffected():
    assert asyncio.run(PostgresDocumentStore(None).ping()) == "unavailable"  # no DSN: never connects
    assert PostgresDocumentStore(None).is_configured() is False


def test_the_test_database_name_rule():
    assert is_test_database_url("postgresql://u:p@127.0.0.1:5433/avx_test")
    assert is_test_database_url("postgresql://u:p@localhost/test_db")
    for bad in (APP_URL, "postgresql://u:p@127.0.0.1:5433/latest_data", "postgresql://u:p@db.example.com/avx_test", "postgresql://u:p@127.0.0.1/contest"):
        assert not is_test_database_url(bad)


def test_the_test_database_may_not_be_the_server_and_database_named_in_DATABASE_URL_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:x@localhost:5433/avx_test")
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://other:y@127.0.0.1:5433/avx_test")  # same server+db, other spelling/credentials
    dsn, reason = safe_test_database(tmp_path / "missing.env")
    assert dsn is None and "same server and database" in reason
    assert "postgresql://" not in reason and "other" not in reason


def test_the_test_database_may_not_be_the_one_named_in_backend_dot_env(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text('GEMINI_API_KEY=not-a-real-key\nDATABASE_URL="postgresql://postgres:pw@localhost:5433/avx_test"\n', encoding="utf-8")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert application_database_urls(env_file) == ["postgresql://postgres:pw@localhost:5433/avx_test"]
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://postgres:pw@127.0.0.1:5433/avx_test")
    dsn, reason = safe_test_database(env_file)
    assert dsn is None and "same server and database" in reason


def test_a_different_database_on_the_same_server_is_allowed(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:x@127.0.0.1:5432/agentvision")
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://postgres:x@127.0.0.1:5432/avx_test")
    assert safe_test_database(tmp_path / "missing.env")[0] is not None
