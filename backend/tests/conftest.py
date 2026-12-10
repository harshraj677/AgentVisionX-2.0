import os

import pytest
from fastapi.testclient import TestClient

os.environ["USAGE_DB_PATH"] = ":memory:"  # before the app is imported: tests never write the real usage file
os.environ["HISTORY_DB_PATH"] = ":memory:"

from app.core.config import Settings
from app.main import create_app
from app.providers.base import LLMProvider, ProviderError, ProviderResult
from app.schemas.chat import Usage


class FakeProvider(LLMProvider):
    """Test double. Lives only in tests; the real app never uses it."""

    name = "gemini"

    def __init__(self, result: ProviderResult | None = None, error: ProviderError | None = None):
        self.result, self.error = result, error
        self.calls = 0  # how many times the (fake) external provider was reached

    def is_configured(self) -> bool:
        return True

    def list_models(self) -> list[str]:
        return ["test-model"]

    def default_model(self) -> str | None:
        return "test-model"

    async def generate(self, messages, model, system=None):
        self.calls += 1
        self.last_messages = messages  # what the provider actually received
        if self.error:
            raise self.error
        return self.result


OK_RESULT = ProviderResult(
    text="Hello!", model="test-model", usage=Usage(input_tokens=3, output_tokens=2, total_tokens=5, source="provider")
)


@pytest.fixture(autouse=True, scope="session")
def _tests_never_open_a_connection_to_a_non_test_database():
    """Safety net for the whole suite. `import app.main` builds an app from the real backend/.env, so a stray test could
    otherwise reach the application's own database. Any real connection attempt by the document store is refused unless the
    database is local and its name contains 'test' (avx_test). In-memory fakes never connect, so they are unaffected."""
    from app.documents.store import PostgresDocumentStore
    from tests.pg_guard import is_test_database_url

    real_get_pool, real_ping = PostgresDocumentStore._get_pool, PostgresDocumentStore.ping

    def check(store):
        if store._dsn and not is_test_database_url(store._dsn):
            raise RuntimeError("refused: tests may only connect to a local database whose name contains 'test'")

    def guarded_get_pool(self):
        check(self)
        return real_get_pool(self)

    async def guarded_ping(self):
        check(self)
        return await real_ping(self)

    PostgresDocumentStore._get_pool, PostgresDocumentStore.ping = guarded_get_pool, guarded_ping
    yield
    PostgresDocumentStore._get_pool, PostgresDocumentStore.ping = real_get_pool, real_ping


@pytest.fixture
def make_client():
    def _make(provider: LLMProvider | None = None, **overrides) -> TestClient:
        settings = Settings(_env_file=None, gemini_api_key=None, openai_api_key=None, **{
            "rate_limit_enabled": False, "provider_config_path": ":memory:",
            "xai_api_key": None, "deepseek_api_key": None, "anthropic_api_key": None, **overrides})
        app = create_app(settings)
        if provider is not None:
            app.state.registry._providers["gemini"] = provider
        return TestClient(app, raise_server_exceptions=False)

    return _make
