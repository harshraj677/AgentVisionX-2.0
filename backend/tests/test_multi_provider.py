"""Multi-provider routing, adapters and the provider settings API. MOCKED: no real provider is contacted. Adapters run
their real SDK clients against a simulated HTTP transport, so request shape and error translation are exercised."""
import asyncio
import json
import logging

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.base import ProviderError
from app.providers.config_store import AgentPolicy, ProviderConfig, ProviderConfigStore
from app.providers.hosted import AnthropicProvider, DeepSeekProvider, OpenAIProvider, XAIProvider
from app.router.router import RoutedFailure, RoutingError
from app.schemas.chat import ChatMessage
from app.usage.context import UsageScope, usage_scope
from app.usage.store import UsageStore
from tests.helpers import ScriptedProvider, bad_request, down, make_router, make_settings, reply, timeout

from app.router.classifier import UNKNOWN  # noqa: E402

MESSAGES = [ChatMessage(role="user", content="first"), ChatMessage(role="assistant", content="second"),
            ChatMessage(role="user", content="third")]
KEY = "sk-test-" + "Qw3rTy9u" * 4


def err(code, status=502):
    return ProviderError(status, code, code)


def pair(first=None, second=None, **kw):
    a = ScriptedProvider("gemini", models=("flash",), script={"flash": first or []})
    b = ScriptedProvider("deepseek", models=("ds",), script={"ds": second or []})
    kw.setdefault("router_provider_priority", "gemini,deepseek")
    kw.setdefault("router_retry_base_delay_seconds", 0)
    return make_router({"gemini": a, "deepseek": b}, **kw), a, b


def go(router, sensitive=False, agent=None, **kw):
    plan = router.plan(UNKNOWN, kw.pop("policy", None), None, None, sensitive, agent=agent)
    return asyncio.run(router.execute(plan, MESSAGES, "rid", system="rules"))


def test_healthy_primary_is_used_alone():
    router, a, b = pair()
    out = go(router)
    assert out.selected.provider == "gemini" and b.calls == [] and not out.info().fallback_used


@pytest.mark.parametrize("failure", [err("rate_limited", 429), timeout(), down(), err("provider_overloaded"), err("model_not_found")])
def test_temporary_failures_fail_over_in_priority_order_keeping_context(failure):
    router, a, b = pair([failure])
    out = go(router)  # no prices are configured: the priority list is the administrator's consent
    info = out.info()
    assert out.selected.provider == "deepseek" and info.fallback_used and failure.code in info.fallback_reason
    assert b.seen_messages == [MESSAGES] and b.seen_system == ["rules"]
    assert [(x.provider, x.outcome) for x in info.attempts] == [("gemini", failure.code), ("deepseek", "success")]


@pytest.mark.parametrize("failure", [err("provider_auth_error"), bad_request(), err("provider_refusal"),
                                     err("provider_quota_exhausted"), err("empty_response")])
def test_permanent_failures_are_reported_not_worked_around(failure):
    router, a, b = pair([failure])
    with pytest.raises(RoutedFailure) as e:
        go(router)
    assert e.value.error.code == failure.code and b.calls == []


def test_all_providers_down():
    router, a, b = pair([down()], [timeout()])
    with pytest.raises(RoutedFailure) as e:
        go(router)
    assert [x.outcome for x in e.value.attempts] == ["provider_error", "provider_timeout"]


def test_retries_are_bounded_with_backoff(monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr("app.router.router.asyncio.sleep", sleep)
    router, a, b = pair([down(), down(), down(), down()], router_max_retries=2, router_retry_base_delay_seconds=1,
                        router_failure_threshold=10)
    out = go(router)
    assert len(a.calls) == 3 and waits == [1, 2] and out.selected.provider == "deepseek"


def test_circuit_breaker_stops_retrying_and_skips_the_broken_provider_next_time():
    router, a, b = pair([down()] * 10, router_max_retries=3, router_failure_threshold=2)
    go(router)
    assert len(a.calls) == 2
    assert go(router).selected.provider == "deepseek" and len(a.calls) == 2


def test_personal_data_never_moves_to_a_backup_provider_unless_listed():
    router, a, b = pair([down()])
    with pytest.raises(RoutedFailure):
        go(router, sensitive=True)
    assert b.calls == []
    router.tracker.record_failure(("gemini", "flash"), "model_not_found")
    with pytest.raises(RoutingError):  # even with the primary out of rotation
        go(router, sensitive=True)
    router, a, b = pair([down()], router_sensitive_providers="gemini,deepseek")
    assert go(router, sensitive=True).selected.provider == "deepseek"


def test_agent_settings_choose_models_limits_and_backup():
    seen = {}

    class Limited(ScriptedProvider):
        async def generate(self, messages, model, system=None, max_tokens=None):
            seen[self.name] = max_tokens
            return await super().generate(messages, model, system)

    a = Limited("gemini", models=("flash",))
    b = Limited("anthropic", models=("sonnet",), script={"opus": [down()]})
    router = make_router({"gemini": a, "anthropic": b})
    router.config.put(ProviderConfig(agents={"writing": AgentPolicy(
        primary_provider="anthropic", primary_model="opus", backup_provider="gemini", max_output_tokens=900)}))
    out = go(router, agent="writing")
    assert b.calls == ["opus"] and a.calls == ["flash"] and seen == {"anthropic": 900, "gemini": 900}
    assert out.info().fallback_used
    assert go(router, agent="analysis").selected.provider == "gemini"  # other agents are unaffected


def test_agent_timeout_triggers_failover():
    class Hanging(ScriptedProvider):
        async def generate(self, messages, model, system=None, max_tokens=None):
            await asyncio.sleep(30)

    router = make_router({"gemini": Hanging("gemini"), "deepseek": ScriptedProvider("deepseek", models=("ds",))},
                         router_provider_priority="gemini,deepseek")
    plan = router.plan(UNKNOWN, None, None, None, False)
    plan.timeout = 0.05
    out = asyncio.run(router.execute(plan, MESSAGES, "rid"))
    assert out.selected.provider == "deepseek" and "provider_timeout" in out.fallback_reason


def test_usage_records_who_answered_and_missing_usage_is_not_zero():
    from app.providers.base import ProviderResult
    from app.schemas.chat import Usage

    router, a, b = pair([down()], [ProviderResult(text="ok", model="ds", usage=Usage())])
    store = UsageStore(":memory:")
    router.recorder = store.record_call
    token = usage_scope.set(UsageScope("me"))
    try:
        go(router)
    finally:
        usage_scope.reset(token)
    stats = store.provider_stats("me")
    assert stats["gemini"]["failures"] == 1 and stats["deepseek"]["backup_calls"] == 1
    assert stats["deepseek"]["total_tokens"] is None and stats["deepseek"]["calls_without_usage"] == 1
    assert stats["deepseek"]["recent_fallbacks"][0]["reason"] == "gemini/flash failed (provider_error)"


def test_an_existing_usage_database_gains_the_new_columns(tmp_path):
    import sqlite3

    path = tmp_path / "usage.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, execution_id TEXT, conversation_id TEXT, "
                   "workflow TEXT NOT NULL, agent TEXT, provider TEXT NOT NULL, model TEXT NOT NULL, input_tokens INTEGER, "
                   "output_tokens INTEGER, total_tokens INTEGER, outcome TEXT NOT NULL, ts TEXT NOT NULL)")
        db.execute("INSERT INTO calls (owner, workflow, provider, model, outcome, ts) VALUES ('me','chat','gemini','m','success','2026-01-01')")
    assert UsageStore(str(path)).provider_stats("me")["gemini"]["model_calls"] == 1


# ---- adapters over a simulated HTTP transport --------------------------------------------------------------------

def adapter(cls, handler, **kw):
    prefix = cls.name
    settings = make_settings(**{f"{prefix}_api_key": KEY, f"{prefix}_model": "model-x", **kw})
    provider = cls(settings)
    client = provider._get_client()
    provider._client = client.with_options(http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
    return provider


def completion(**choice):
    body = {"id": "c", "object": "chat.completion", "created": 0, "model": "model-x",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "hello"}, **choice}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}}
    return httpx2.Response(200, json=body)


@pytest.mark.parametrize("cls, host, limit", [(OpenAIProvider, "api.openai.com", "max_completion_tokens"),
                                              (XAIProvider, "api.x.ai", "max_tokens"),
                                              (DeepSeekProvider, "api.deepseek.com", "max_tokens")])
def test_openai_compatible_requests(cls, host, limit):
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), auth=request.headers["authorization"], body=json.loads(request.content))
        return completion()

    result = asyncio.run(adapter(cls, handler).generate(MESSAGES, None, system="rules", max_tokens=50))
    assert host in seen["url"] and seen["auth"] == f"Bearer {KEY}"
    assert [m["role"] for m in seen["body"]["messages"]] == ["system", "user", "assistant", "user"]
    assert seen["body"][limit] == 50 and result.text == "hello" and result.usage.total_tokens == 7


def test_anthropic_request_and_usage():
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), body=json.loads(request.content))
        return httpx2.Response(200, json={"id": "m", "type": "message", "role": "assistant", "model": "model-x",
                                          "content": [{"type": "text", "text": "hi"}], "stop_reason": "end_turn",
                                          "stop_sequence": None, "usage": {"input_tokens": 3, "output_tokens": 4}})

    result = asyncio.run(adapter(AnthropicProvider, handler).generate(MESSAGES, None, system="rules"))
    assert seen["url"].endswith("/v1/messages") and seen["body"]["system"] == "rules" and seen["body"]["max_tokens"] == 8192
    assert result.text == "hi" and result.usage.total_tokens == 7


@pytest.mark.parametrize("cls", [OpenAIProvider, AnthropicProvider, DeepSeekProvider])
@pytest.mark.parametrize("status, code", [(429, "rate_limited"), (401, "provider_auth_error"), (402, "provider_quota_exhausted"),
                                          (404, "model_not_found"), (400, "provider_bad_request"), (503, "provider_overloaded"),
                                          (529, "provider_overloaded"), (500, "provider_error")])
def test_errors_are_translated_and_never_carry_the_key(cls, status, code, caplog):
    handler = lambda request: httpx2.Response(status, json={"error": {"message": f"bad {KEY}", "type": "x"}})  # noqa: E731
    caplog.set_level(logging.DEBUG, logger="agentvision")
    with pytest.raises(ProviderError) as e:
        asyncio.run(adapter(cls, handler).generate(MESSAGES, None))
    assert e.value.code == code and KEY not in e.value.message and KEY not in caplog.text


def test_timeouts_connection_errors_and_refusals():
    def slow(request):
        raise httpx2.ReadTimeout("slow", request=request)

    def offline(request):
        raise httpx2.ConnectError("offline", request=request)

    for handler, code in ((slow, "provider_timeout"), (offline, "provider_error"),
                          (lambda r: completion(finish_reason="content_filter"), "provider_refusal")):
        with pytest.raises(ProviderError) as e:
            asyncio.run(adapter(OpenAIProvider, handler).generate(MESSAGES, None))
        assert e.value.code == code


def test_a_key_alone_does_not_enable_a_provider():
    settings = make_settings(openai_api_key=KEY, openai_model="model-x")
    store = ProviderConfigStore()
    provider = OpenAIProvider(settings, store)
    assert provider.is_configured() and not provider.is_enabled()
    store.put(ProviderConfig(enabled={"openai": True}))
    assert provider.is_enabled()
    assert OpenAIProvider(make_settings(openai_api_key=KEY, router_enabled_providers="openai")).is_enabled()
    assert OpenAIProvider(make_settings()).list_models() == []


# ---- settings API ----------------------------------------------------------------------------------------------

def client_for(tmp_path, **kw):
    path = str(tmp_path / "providers.json")
    app = create_app(make_settings(gemini_api_key="g-" + KEY, openai_api_key=KEY, openai_model="model-x",
                                   provider_config_path=path, **kw))
    return app, TestClient(app, raise_server_exceptions=False), path


def test_listing_shows_state_without_keys(tmp_path):
    app, client, _ = client_for(tmp_path)
    r = client.get("/api/providers")
    data = r.json()
    rows = {p["name"]: p for p in data["providers"]}
    assert KEY not in r.text and data["can_edit"] is True
    assert rows["gemini"]["role"] == "primary" and rows["openai"]["configured"] and not rows["openai"]["enabled"]
    assert rows["openai"]["unavailable_reason"].startswith("not enabled") and rows["xai"]["configured"] is False
    assert rows["openai"]["estimated_cost"] is None and rows["openai"]["total_tokens"] is None


def test_enabling_requires_a_successful_test_then_persists(tmp_path):
    app, client, path = client_for(tmp_path)
    want = {"priority": ["openai", "gemini"], "enabled": {"openai": True}}
    refused = client.put("/api/providers/config", json=want)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "provider_not_verified"
    assert client.put("/api/providers/config", json={"enabled": {"xai": True}}).json()["error"]["code"] == "provider_not_configured"

    app.state.registry._providers["openai"] = fake = ScriptedProvider("openai", models=("model-x",), script={"model-x": [reply("OK")]})
    fake.is_enabled = lambda: False
    assert client.post("/api/providers/openai/test").json()["ok"] is True
    saved = client.put("/api/providers/config", json=want)
    assert saved.status_code == 200 and saved.json()["priority"] == ["openai", "gemini"]
    assert ProviderConfigStore(path).get().priority == ["openai", "gemini"]
    assert KEY not in open(path, encoding="utf-8").read()


def test_a_failed_test_reports_why(tmp_path):
    app, client, _ = client_for(tmp_path)
    app.state.registry._providers["openai"] = ScriptedProvider("openai", models=("m",), script={"m": [err("provider_auth_error")]})
    r = client.post("/api/providers/openai/test").json()
    assert r["ok"] is False and r["code"] == "provider_auth_error"


def test_only_this_computer_may_change_providers_in_development(tmp_path):
    app, _, _ = client_for(tmp_path)
    phone = TestClient(app, raise_server_exceptions=False, client=("192.168.1.50", 5000))
    assert phone.get("/api/providers").json()["can_edit"] is False
    for r in (phone.put("/api/providers/config", json={}), phone.post("/api/providers/gemini/test")):
        assert r.status_code == 403 and r.json()["error"]["code"] == "admin_required"


def test_unknown_fields_and_providers_are_rejected(tmp_path):
    _, client, _ = client_for(tmp_path)
    for body in ({"priority": ["mistral"]}, {"api_key": "x"}, {"models": {"openai": "bad model; rm"}}):
        assert client.put("/api/providers/config", json=body).status_code == 422


def test_a_disabled_agent_is_not_run(tmp_path):
    from app.agents.router import decide

    app, _, _ = client_for(tmp_path)
    app.state.provider_config.put(ProviderConfig(agents={"search": AgentPolicy(enabled=False), "writing": AgentPolicy(enabled=False)}))
    kept = app.state.orchestrator._apply_disabled(decide(True, True, True, True, reasoning="r"))
    assert kept.selected_agents == ["analysis", "writing", "quality"] and not kept.needs_web_search


def test_polling_documents_does_not_use_the_expensive_budget_but_work_does():
    from app.core.hardening import is_expensive

    for path in ("/api/documents", "/api/documents/abc", "/api/documents/abc/pages", "/api/documents/abc/text"):
        assert not is_expensive(path, "GET"), path
    for path, method in (("/api/documents", "POST"), ("/api/documents/ask", "POST"), ("/api/documents/abc/reindex", "POST"),
                         ("/api/providers/openai/test", "POST")):
        assert is_expensive(path, method), path


def test_an_answer_written_by_a_backup_is_reported_with_the_reason():
    from app.agents.llm import AgentLLM, ModelChoice, UsageMeter

    router, a, b = pair([down()])
    meter = UsageMeter()
    asyncio.run(AgentLLM(router, ModelChoice(None, None, None, False), "rid").text("rules", "q", UNKNOWN, meter))
    total = UsageMeter()
    total.merge(meter)
    assert [(f["provider"], f["model"]) for f in total.fallbacks] == [("deepseek", "ds")]
    assert "provider_error" in total.fallbacks[0]["reason"]
