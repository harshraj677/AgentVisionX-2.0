"""Multi-agent runs against the REAL providers. Skipped unless RUN_REAL_PROVIDER_TESTS=1. They spend API quota.

Needs GEMINI_API_KEY (all tests) and TAVILY_API_KEY (the web workflows), read from the environment or backend/.env.
    RUN_REAL_PROVIDER_TESTS=1 python -m pytest -m real_providers -s
Queries are fixed and contain nothing personal."""
import os
import time

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

pytestmark = [pytest.mark.real_providers,
              pytest.mark.skipif(os.environ.get("RUN_REAL_PROVIDER_TESTS") != "1", reason="set RUN_REAL_PROVIDER_TESTS=1")]


def _set(name: str) -> bool:
    key = getattr(Settings(), name)
    return bool(key and key.get_secret_value())


def run(query: str, **extra) -> dict:
    if not _set("gemini_api_key"):
        pytest.skip("GEMINI_API_KEY is not set")
    settings = Settings(auth_mode="dev_header", environment="development", rate_limit_enabled=False,
                        database_url=None, usage_db_path=":memory:", allowed_hosts="", agent_retry_delay_seconds=8)
    with TestClient(create_app(settings)) as client:
        r = client.post("/api/executions", json={"workflow": "agents", "agents": {"query": query, **extra}})
        assert r.status_code == 202, r.text
        execution_id = r.json()["execution_id"]
        deadline = time.monotonic() + 320
        while time.monotonic() < deadline:
            s = client.get(f"/api/executions/{execution_id}").json()
            if s["status"] in ("completed", "failed", "cancelled"):
                print(f"\n{query!r}\n  status={s['status']} error={(s['error'] or {}).get('code')} ms={s['duration_ms']}")
                print("  routing=", (s.get("orchestration") or {}).get("routing"))
                print("  nodes=", [(n["id"], n["status"], n["attempts"]) for n in s["nodes"]])
                print("  usage=", s["usage"])
                if s["result"]:
                    print("  quality=", s["result"]["quality"]["status"], "revisions=", s["result"]["quality"]["revisions"])
                u = client.get("/api/usage/summary").json()
                print("  tracked=", u["totals"], "rate_limited=", u["rate_limit_errors"])
                print("  by_agent=", {a["agent_id"]: (a["total_tokens"], a["model_calls"], a["calls_without_usage"])
                                     for a in client.get("/api/usage/agents").json()["agents"] if a["model_calls"]})
                print("  quota=", [(q["provider"], q["available"], q["used"], q["limit"]) for q in u["quota"]])
                if s["status"] == "completed" and not s["result"]["calls_without_usage"]:
                    assert u["totals"]["total_tokens"] == s["usage"]["total_tokens"]
                return s
            time.sleep(1)
        raise AssertionError("did not finish")


def check(s: dict, agents: list[str]) -> None:
    assert s["status"] == "completed", s["error"]
    assert s["orchestration"]["routing"]["source"] == "model"
    assert s["result"]["selected_agents"] == agents
    assert s["result"]["response"].strip() and s["result"]["quality"]["status"] in ("approved", "rejected")


def test_real_writing_workflow():
    check(run("Write a short professional email requesting an internship."), ["writing", "quality"])


def test_real_analysis_workflow():
    check(run("Analyze a monolith versus microservices for a two-person team and recommend one."),
          ["analysis", "writing", "quality"])


def test_real_follow_up_uses_the_conversation():
    history = [{"role": "user", "content": "Explain what HTTP caching is."},
               {"role": "assistant", "content": "HTTP caching stores responses so they can be reused."}]
    s = run("Give one example of it in two sentences.", history=history)
    assert s["status"] == "completed", s["error"]
    assert "cach" in s["result"]["response"].lower()


def test_real_search_and_research_workflow():
    if not _set("tavily_api_key"):
        pytest.skip("TAVILY_API_KEY is not set")
    s = run("Find the latest developments in AI.")
    assert s["status"] == "completed", s["error"]
    assert {"search", "research", "writing", "quality"} <= set(s["result"]["selected_agents"])
    assert s["result"]["sources"]
