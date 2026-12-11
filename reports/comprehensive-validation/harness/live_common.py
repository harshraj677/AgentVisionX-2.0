"""Shared setup for the REAL-provider experiments. Uses the keys in backend/.env without ever reading or printing them.
Everything stored goes to a temporary folder; the application's own database and data files are not touched.
Every real call is counted against a hard cap."""
import json
import os
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[3] / "backend"
OUT = Path(os.environ.get("AUDIT_EVIDENCE") or Path(__file__).resolve().parents[1] / "evidence")
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)  # Settings reads ./.env
os.environ["USAGE_DB_PATH"] = ":memory:"
os.environ["HISTORY_DB_PATH"] = ":memory:"

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

CAPS = {"gemini": 110, "tavily": 12, "embedding": 20}
LEDGER = OUT / "live_call_ledger.json"


def ledger() -> dict:
    return json.loads(LEDGER.read_text()) if LEDGER.exists() else {k: 0 for k in CAPS}


def spend(kind: str) -> None:
    data = ledger()
    if data[kind] >= CAPS[kind]:
        raise RuntimeError(f"experiment cap reached for {kind}")
    data[kind] += 1
    LEDGER.write_text(json.dumps(data))


def live_client(**overrides) -> TestClient:
    settings = Settings(**{"database_url": None, "auth_mode": "dev_header", "usage_db_path": ":memory:",
                           "history_db_path": ":memory:", "provider_config_path": ":memory:",
                           "rate_limit_enabled": False, "log_level": "WARNING", **overrides})
    app = create_app(settings)
    gemini = app.state.registry.get("gemini")
    real_generate = gemini.generate

    async def counted(*args, **kwargs):
        spend("gemini")
        return await real_generate(*args, **kwargs)

    gemini.generate = counted
    search = app.state.research.search
    real_search = search.search

    async def counted_search(*args, **kwargs):
        spend("tavily")
        return await real_search(*args, **kwargs)

    search.search = counted_search
    embedder = app.state.documents.embedder
    real_embed = embedder.embed

    async def counted_embed(*args, **kwargs):
        spend("embedding")
        return await real_embed(*args, **kwargs)

    embedder.embed = counted_embed
    client = TestClient(app, raise_server_exceptions=False)
    client.__enter__()
    return client


def wait(client, execution_id, limit=320):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        snapshot = client.get(f"/api/executions/{execution_id}").json()
        if snapshot["status"] in ("completed", "failed", "cancelled"):
            return snapshot
        time.sleep(0.25)
    raise RuntimeError("timed out")
