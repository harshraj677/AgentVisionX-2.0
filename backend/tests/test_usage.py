"""Chat routing through the agents workflow, token accounting and the usage API. The model and web search are fakes."""
import asyncio
import json
import threading

import httpx
import pytest

from app.agents.router import ROUTER_SYSTEM
from app.core.config import Settings
from app.providers.base import ProviderError
from app.schemas.chat import Usage
from app.usage.context import UsageScope, usage_agent, usage_scope
from app.usage.quota import GEMINI, provider_quota, tavily_quota
from app.usage.store import UsageStore
from tests.agent_fakes import AgentProvider, routing, verdict
from tests.auth_fakes import KEY_A, FakeJwks, bearer, install_fake_jwks, oidc_settings, token
from tests.helpers import make_settings
from tests.research_fakes import TAVILY_KEY, FakeSearch
from tests.test_agents_api import SECRET, body, start_client, wait  # noqa: F401  (start_client is a fixture)
from tests.test_executions_api import drain, start

USED = Usage(input_tokens=10, output_tokens=5, total_tokens=15, source="provider")


def chat(client, query="What is HTTPS?", headers=None, **extra):
    kw = {"headers": headers} if headers else {}
    started = start(client, body(query, **extra), **kw)
    if not headers:
        return wait(client, started["execution_id"])
    for _ in range(2000):
        s = client.get(f"/api/executions/{started['execution_id']}", headers=headers).json()
        if s["status"] != "running":
            return s
        threading.Event().wait(0.01)
    raise AssertionError("execution did not finish")


def get(client, path, **kw):
    r = client.get(f"/api/usage/{path}", **kw)
    assert r.status_code == 200, r.text
    return r.json()


def agents_by_id(client, **kw):
    return {a["agent_id"]: a for a in get(client, "agents", **kw)["agents"]}


# ---- chat routing ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("category, flags, agents", [
    ("explanation", dict(analysis=True), ["analysis", "writing", "quality"]),
    ("writing", dict(), ["writing", "quality"]),
    ("current_information", dict(search=True, research=True), ["search", "research", "writing", "quality"]),
    ("comparison", dict(analysis=True), ["analysis", "writing", "quality"]),
    ("research", dict(search=True, research=True, analysis=True),
     ["search", "research", "analysis", "writing", "quality"]),
])
def test_chat_message_is_classified_and_agents_are_selected_for_it(start_client, category, flags, agents):
    reply = json.dumps({**json.loads(routing(**flags)), "task_category": category})
    s = chat(start_client(AgentProvider(router=reply, writing="Answer [1]" if flags.get("search") else "Answer")))
    assert s["status"] == "completed", s["error"]
    assert s["orchestration"]["routing"]["task_category"] == category
    assert s["result"]["selected_agents"] == agents


def test_unknown_category_is_shown_as_general_and_selects_nothing(start_client):
    reply = json.dumps({**json.loads(routing()), "task_category": "launch_rockets"})
    s = chat(start_client(AgentProvider(router=reply)))
    assert s["orchestration"]["routing"]["task_category"] == "general"
    assert s["result"]["selected_agents"] == ["writing", "quality"]


def test_earlier_turns_reach_router_and_writer_and_a_follow_up_search_is_self_contained(start_client):
    provider, search = AgentProvider(router=routing(search=True), writing="Answer [1]"), FakeSearch()
    s = chat(start_client(provider, search), "and its weight?",
             history=[{"role": "user", "content": "what is a flux capacitor"}, {"role": "assistant", "content": "A device."}])
    assert s["status"] == "completed", s["error"]
    assert "flux capacitor" in provider.prompt("router") and "flux capacitor" in provider.prompt("writing")
    assert search.calls[0]["query"] == "test query"


def test_a_secret_in_earlier_turns_stops_the_request_before_any_model_call(start_client):
    provider = AgentProvider()
    s = chat(start_client(provider), "hello",
             history=[{"role": "user", "content": f"my key is {SECRET}"}, {"role": "assistant", "content": "ok"}])
    assert s["status"] == "failed" and s["error"]["code"].startswith("privacy_")
    assert provider.calls == []


# ---- token accounting --------------------------------------------------------------------------------------------------
def test_tokens_are_recorded_per_agent_execution_conversation_and_user(start_client):
    client = start_client(AgentProvider(router=routing(analysis=True)))
    first = chat(client, conversation_id="conv-1")
    chat(client, conversation_id="conv-2")
    summary = get(client, "summary")
    assert summary["totals"] == {"input_tokens": 80, "output_tokens": 40, "total_tokens": 120,
                                 "model_calls": 8, "calls_without_usage": 0}
    assert summary["executions"] == {"total": 2, "completed": 2, "failed": 0, "cancelled": 0}
    assert [(m["provider"], m["model"], m["total_tokens"]) for m in summary["models"]] == [("gemini", "test-model", 120)]
    agents = agents_by_id(client)
    assert set(agents) == {"search", "research", "analysis", "writing", "quality", "router"}
    for name in ("router", "analysis", "writing", "quality"):
        assert (agents[name]["total_tokens"], agents[name]["model_calls"]) == (30, 2), name
    assert (agents["writing"]["runs"], agents["writing"]["succeeded"]) == (2, 2)
    assert agents["writing"]["average_duration_ms"] is not None
    assert agents["search"]["total_tokens"] is None and agents["search"]["runs"] == 0 and not agents["search"]["uses_model"]
    mine = get(client, "executions?conversation_id=conv-1")
    assert mine["conversation_totals"]["total_tokens"] == 60
    [row] = mine["executions"]
    assert (row["execution_id"], row["total_tokens"], row["status"]) == (first["execution_id"], 60, "completed")
    assert row["agents"] == ["analysis", "writing", "quality"] and row["started_at"]


def test_no_query_or_reply_text_is_stored(start_client):
    client = start_client(AgentProvider(writing="REPLY-MARKER"))
    chat(client, "QUERY-MARKER please")
    dump = "\n".join(client.app.state.usage._db.iterdump())
    assert "QUERY-MARKER" not in dump and "REPLY-MARKER" not in dump


def test_unreported_usage_stays_unavailable_and_is_counted(start_client):
    client = start_client(AgentProvider(usage=False))
    s = chat(client)
    assert s["result"]["usage"]["total_tokens"] is None and s["result"]["calls_without_usage"] == 4
    totals = get(client, "summary")["totals"]
    assert totals == {"input_tokens": None, "output_tokens": None, "total_tokens": None,
                      "model_calls": 4, "calls_without_usage": 4}


def test_a_retried_call_is_counted_once_per_real_call(start_client):
    failure = ProviderError(504, "provider_timeout", "slow")
    provider = AgentProvider(router=routing(), writing=[failure, "Answer"])
    client = start_client(provider)
    s = chat(client)
    assert s["status"] == "completed", s["error"]
    writing = agents_by_id(client)["writing"]
    assert writing["model_calls"] == provider.roles().count("writing") == 2
    assert writing["calls_without_usage"] == 1 and writing["total_tokens"] == 15 and writing["runs"] == 1
    assert get(client, "summary")["totals"]["model_calls"] == len(provider.calls)
    assert s["result"]["calls_without_usage"] == 1


def test_quality_revision_calls_are_included(start_client):
    provider = AgentProvider(router=routing(), quality=[verdict(False), verdict()])
    client = start_client(provider)
    s = chat(client)
    assert s["result"]["quality"]["revisions"] == 1
    agents = agents_by_id(client)
    assert (agents["writing"]["total_tokens"], agents["quality"]["total_tokens"]) == (30, 30)
    assert get(client, "summary")["totals"]["total_tokens"] == 75 == s["result"]["usage"]["total_tokens"]


def test_rate_limit_errors_are_counted_separately(start_client):
    client = start_client(AgentProvider(router=routing(), writing=ProviderError(429, "rate_limited", "busy")))
    s = chat(client)
    assert s["status"] == "failed"
    summary = get(client, "summary")
    assert summary["rate_limit_errors"] >= 1 and summary["executions"]["failed"] == 1
    assert agents_by_id(client)["writing"]["failed"] == 1


def test_a_cancelled_call_is_recorded_without_usage(start_client):
    gate = threading.Event()
    provider = AgentProvider(router=routing(), writing=("wait", gate, "late"))
    client = start_client(provider)
    execution_id = start(client, body())["execution_id"]
    assert provider.entered["writing"].wait(10)
    assert client.post(f"/api/executions/{execution_id}/cancel").status_code in (200, 202)
    assert wait(client, execution_id)["status"] == "cancelled"
    summary = get(client, "summary")
    assert summary["executions"]["cancelled"] == 1
    assert summary["totals"]["model_calls"] == 2 and summary["totals"]["calls_without_usage"] == 1
    assert agents_by_id(client)["writing"]["cancelled"] == 1


def test_direct_chat_calls_count_tokens_but_not_executions(make_client):
    from tests.conftest import OK_RESULT, FakeProvider

    client = make_client(FakeProvider(OK_RESULT))
    assert client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]}).status_code == 200
    summary = get(client, "summary")
    assert summary["totals"]["total_tokens"] == 5 and summary["executions"]["total"] == 0


def test_websocket_reports_live_agent_progress(start_client):
    client = start_client(AgentProvider(router=routing(analysis=True)))
    execution_id = start(client, body())["execution_id"]
    with client.websocket_connect(f"/api/executions/{execution_id}/ws") as ws:
        messages, _ = drain(ws)
    text = json.dumps(messages)
    assert "agent_analysis" in text and "agent_quality" in text and "completed" in text


# ---- history -----------------------------------------------------------------------------------------------------------
def test_history_buckets_by_local_day_week_and_month():
    store = UsageStore(":memory:")
    rows = [("2026-03-01T20:00:00+00:00", 10), ("2026-03-02T09:00:00+00:00", 20), ("2026-04-10T09:00:00+00:00", None)]
    store._connect()
    store._write("INSERT INTO calls (owner, workflow, agent, provider, model, total_tokens, outcome, ts) "
                 "VALUES ('', 'agents', 'writing', 'gemini', 'm', ?, 'success', ?)", [(n, ts) for ts, n in rows])
    days = store.history("", "day", 0, 14)
    assert [(b["start"], b["total_tokens"]) for b in days] == [("2026-03-01", 10), ("2026-03-02", 20), ("2026-04-10", None)]
    assert days[2]["calls_without_usage"] == 1 and days[0]["by_agent"] == {"writing": 10}
    assert [b["start"] for b in store.history("", "day", 330, 14)][0] == "2026-03-02"  # IST moves 20:00 to the next day
    assert [(b["start"], b["total_tokens"]) for b in store.history("", "week", 0, 14)] == [
        ("2026-02-23", 10), ("2026-03-02", 20), ("2026-04-06", None)]
    assert [(b["start"], b["total_tokens"]) for b in store.history("", "month", 0, 14)] == [
        ("2026-03-01", 30), ("2026-04-01", None)]
    assert len(store.history("", "day", 0, 1)) == 1
    assert store.history("someone-else", "day", 0, 14) == []


# ---- storage -----------------------------------------------------------------------------------------------------------
def record(store, owner="", usage=USED):
    scope, agent = usage_scope.set(UsageScope(owner)), usage_agent.set("writing")
    try:
        store.record_call("gemini", "m", usage, "success")
    finally:
        usage_scope.reset(scope)
        usage_agent.reset(agent)


def test_usage_survives_a_restart(tmp_path):
    path = str(tmp_path / "sub" / "usage.db")
    record(UsageStore(path))
    again = UsageStore(path)
    assert again.totals("")["total_tokens"] == 15 and again.persistence == "sqlite"


def test_unwritable_database_falls_back_to_memory_and_says_so(tmp_path):
    (tmp_path / "blocker").write_text("a file, not a folder")
    store = UsageStore(str(tmp_path / "blocker" / "usage.db"))
    record(store)
    assert store.totals("")["total_tokens"] == 15 and store.persistence == "memory"


def test_estimates_are_never_recorded_as_provider_usage():
    store = UsageStore(":memory:")
    record(store, usage=Usage(total_tokens=999, source="unavailable"))
    assert store.totals("")["total_tokens"] is None


# ---- isolation and authentication --------------------------------------------------------------------------------------
def test_users_only_ever_see_their_own_usage(start_client):
    settings = {k: v for k, v in oidc_settings().model_dump().items() if k.startswith(("auth_", "environment"))}
    client = start_client(AgentProvider(), **settings)
    install_fake_jwks(client.app, FakeJwks(KEY_A))
    a, b = bearer(token(sub="user-a")), bearer(token(sub="user-b"))
    s = chat(client, headers=a, conversation_id="shared-id")
    assert s["status"] == "completed", s["error"]
    assert get(client, "summary", headers=a)["totals"]["total_tokens"] == 60
    other = get(client, "summary", headers=b)
    assert other["totals"]["model_calls"] == 0 and other["executions"]["total"] == 0 and other["models"] == []
    assert agents_by_id(client, headers=b)["writing"]["runs"] == 0
    assert get(client, "history", headers=b)["buckets"] == []
    theirs = get(client, "executions?conversation_id=shared-id", headers=b)
    assert theirs["executions"] == [] and theirs["conversation_totals"]["model_calls"] == 0
    for path in ("summary", "agents", "history", "executions"):
        assert client.get(f"/api/usage/{path}").status_code == 401


@pytest.mark.parametrize("query", ["history?bucket=year", "history?tz_offset_minutes=9999", "executions?limit=0",
                                   "executions?conversation_id=a%20b"])
def test_bad_usage_parameters_are_rejected(make_client, query):
    assert make_client().get(f"/api/usage/{query}").status_code == 422


# ---- quota -------------------------------------------------------------------------------------------------------------
def quota_with(status, payload):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(status, json=payload)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await tavily_quota(make_settings(tavily_api_key=TAVILY_KEY), http)

    return asyncio.run(go()), seen


def test_tavily_quota_comes_from_the_official_endpoint_only():
    found, seen = quota_with(200, {"account": {"plan_usage": 150, "plan_limit": 1000}})
    assert (found["available"], found["used"], found["limit"], found["remaining"]) == (True, 150, 1000, 850)
    assert str(seen[0].url) == "https://api.tavily.com/usage" and seen[0].headers["Authorization"] == f"Bearer {TAVILY_KEY}"
    assert TAVILY_KEY not in json.dumps(found)


@pytest.mark.parametrize("status, payload", [(401, {}), (200, {}), (200, {"account": {"plan_usage": 5, "plan_limit": None}})])
def test_missing_figures_mean_unavailable_not_a_guess(status, payload):
    found, _ = quota_with(status, payload)
    assert not found["available"] and found["limit"] is None and found["remaining"] is None


def test_gemini_has_no_quota_figures_and_oidc_hides_account_figures():
    assert not GEMINI["available"] and GEMINI["remaining"] is None
    shown = asyncio.run(provider_quota(oidc_settings(tavily_api_key=TAVILY_KEY)))
    assert [q["available"] for q in shown] == [False, False]


# ---- agent management --------------------------------------------------------------------------------------------------
def test_agent_list_reports_real_configuration(make_client):
    client = make_client(AgentProvider(), tavily_api_key=None)
    agents = {a["id"]: a for a in client.get("/api/agents").json()["agents"]}
    assert list(agents) == ["search", "research", "analysis", "writing", "quality"]
    assert not agents["search"]["enabled"] and "TAVILY_API_KEY" in agents["search"]["disabled_reason"]
    assert agents["writing"]["enabled"] and agents["writing"]["provider"] == "gemini"
    assert agents["writing"]["models"] == ["test-model"] and agents["writing"]["description"]


def test_quota_is_asked_of_the_provider_at_most_once_a_minute(monkeypatch):
    from app.usage import quota

    asked, now = [], [0.0]

    async def fake(settings, http=None):
        asked.append(1)
        return {"provider": "tavily", "n": len(asked)}

    monkeypatch.setattr(quota, "tavily_quota", fake)
    monkeypatch.setattr(quota, "_cache", {})
    settings = make_settings(tavily_api_key=TAVILY_KEY)

    def ask():
        return asyncio.run(quota.cached_tavily_quota(settings, clock=lambda: now[0]))["n"]

    assert (ask(), ask()) == (1, 1)
    now[0] = 61
    assert ask() == 2
