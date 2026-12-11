"""Phase 7 (tokens and cost) and Phase 8 (failover). MOCKED: no provider is contacted. The four hosted adapters run their real
SDK clients against a simulated HTTP transport; routing and cost code is the application's own."""
import asyncio
import json
from datetime import datetime, timezone

import httpx2
import pytest

from app.api.cost import build_report, call_cost, price_for
from app.providers.base import ProviderError, ProviderResult
from app.providers.config_store import AgentPolicy, ProviderConfig
from app.providers.hosted import AnthropicProvider, DeepSeekProvider, OpenAIProvider, XAIProvider
from app.router.availability import AvailabilityTracker
from app.router.classifier import UNKNOWN
from app.router.router import RoutedFailure, RoutingError
from app.schemas.chat import ChatMessage, Usage
from app.schemas.cost import Price
from tests.agent_fakes import DEFAULTS, AgentProvider, routing, verdict
from tests.helpers import Clock, ScriptedProvider, make_router
from tests.research_fakes import FakeSearch
from tests.test_multi_provider import adapter, completion, err, go, pair

HOSTED = {"openai": OpenAIProvider, "xai": XAIProvider, "deepseek": DeepSeekProvider, "anthropic": AnthropicProvider}
ASK = [ChatMessage(role="user", content="hi")]


def ok_body(name, usage=True):
    if name == "anthropic":
        body = {"id": "m", "type": "message", "role": "assistant", "model": "model-x", "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "hello"}],
                "usage": {"input_tokens": 11, "output_tokens": 7} if usage else {"input_tokens": None, "output_tokens": None}}
    else:
        body = json.loads(completion().content)
        if usage:
            body["usage"] = {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
        else:
            body.pop("usage", None)
    return body


@pytest.mark.parametrize("name", list(HOSTED))
def test_adapter_success_and_usage(case, name):
    c = case(f"FAIL-{name}-usage", "Provider adapters", f"{name}: success, reported usage and missing usage",
             "11/7/18 when reported; unknown (not zero) when absent", "simulated HTTP 200 responses")
    with_usage = asyncio.run(adapter(HOSTED[name], lambda r: httpx2.Response(200, json=ok_body(name))).generate(ASK, None))
    without = asyncio.run(adapter(HOSTED[name], lambda r: httpx2.Response(200, json=ok_body(name, False))).generate(ASK, None))
    c.actual({"with": with_usage.usage.model_dump(), "without": without.usage.model_dump()})
    assert (with_usage.usage.input_tokens, with_usage.usage.output_tokens, with_usage.usage.total_tokens) == (11, 7, 18)
    assert without.usage.total_tokens is None


@pytest.mark.parametrize("name", list(HOSTED))
def test_adapter_error_translation(case, name):
    c = case(f"FAIL-{name}-errors", "Provider adapters", f"{name}: HTTP errors and network failures",
             "401 auth, 402 quota, 404 model, 429 rate, 503 overloaded, 400 bad request, 500 error, network, timeout",
             "simulated HTTP responses and transport exceptions")

    def code_for(handler):
        try:
            asyncio.run(adapter(HOSTED[name], handler).generate(ASK, None))
        except ProviderError as exc:
            return exc.code
        return "no error"

    got = {status: code_for(lambda r, s=status: httpx2.Response(s, json={"error": {"message": "secret echo"}}))
           for status in (401, 402, 404, 429, 503, 400, 500)}

    def refuse(request):
        raise httpx2.ConnectError("down")

    def slow(request):
        raise httpx2.ReadTimeout("slow")

    got["network"], got["timeout"] = code_for(refuse), code_for(slow)
    c.actual(got)
    assert got == {401: "provider_auth_error", 402: "provider_quota_exhausted", 404: "model_not_found", 429: "rate_limited",
                   503: "provider_overloaded", 400: "provider_bad_request", 500: "provider_error",
                   "network": "provider_error", "timeout": "provider_timeout"}


@pytest.mark.parametrize("cid, failure, switches", [
    ("FAIL-10", "provider_timeout", True), ("FAIL-11", "rate_limited", True), ("FAIL-12", "provider_error", True),
    ("FAIL-13", "provider_overloaded", True), ("FAIL-14", "model_not_found", True),
    ("FAIL-15", "provider_auth_error", False), ("FAIL-16", "provider_quota_exhausted", False),
    ("FAIL-17", "provider_bad_request", False), ("FAIL-18", "provider_refusal", False),
])
def test_failover_policy(case, cid, failure, switches):
    c = case(cid, "Failover", f"primary fails with {failure}", "backup used" if switches else "error reported, backup untouched",
             "gemini first, deepseek second (scripted)")
    router, a, b = pair([err(failure)])
    try:
        out = go(router)
        result = {"used": out.selected.provider, "backup_calls": len(b.calls)}
    except RoutedFailure as exc:
        result = {"error": exc.error.code, "backup_calls": len(b.calls)}
    c.actual(result)
    assert (len(b.calls) == 1) is switches


@pytest.mark.parametrize("cid, failure", [("FAIL-19", "provider_auth_error"), ("FAIL-20", "provider_quota_exhausted")])
def test_broken_primary_is_not_bypassed_on_the_next_request(case, cid, failure):
    c = case(cid, "Failover", f"second request after the primary reported {failure}",
             "still reported; the backup is not silently used", "two requests through one router", bug="BUG-001")
    router, a, b = pair([err(failure)])
    with pytest.raises(RoutedFailure):
        go(router)
    try:
        out = go(router)
        result = {"used": out.selected.provider, "backup_calls": len(b.calls)}
    except RoutingError as exc:
        result = {"error": exc.code, "backup_calls": len(b.calls)}
    c.actual(result)
    assert not b.calls


def test_retry_limit(case):
    c = case("FAIL-21", "Failover", "same-model retries", "router_max_retries=2 gives 3 attempts on the primary, then backup",
             "three timeouts scripted")
    router, a, b = pair([err("provider_timeout", 504)] * 3, router_max_retries=2)
    out = go(router)
    c.actual({"primary_calls": len(a.calls), "backup_calls": len(b.calls), "used": out.selected.provider})
    assert len(a.calls) == 3 and len(b.calls) == 1


def test_circuit_breaker_opens_and_recovers(case):
    c = case("FAIL-22", "Failover", "circuit breaker", "3 temporary failures block the model; usable again after 60 s",
             "fake clock", kind="unit")
    clock = Clock()
    tracker = AvailabilityTracker(3, 60, clock)
    key = ("gemini", "flash")
    states = []
    for _ in range(3):
        tracker.record_failure(key, "provider_timeout")
        states.append(tracker.is_available(key))
    clock.now += 61
    states.append(tracker.is_available(key))
    c.actual(states)
    assert states == [True, True, False, True]


def test_per_agent_provider_choice(case):
    c = case("FAIL-23", "Failover", "per-agent provider setting", "that agent uses its provider; others use the priority list",
             "agents={'writing': deepseek}")
    router, a, b = pair()
    router.config.put(ProviderConfig(enabled={"deepseek": True}, agents={"writing": AgentPolicy(primary_provider="deepseek")}))
    writing, analysis = go(router, agent="writing"), go(router, agent="analysis")
    c.actual({"writing": writing.selected.provider, "analysis": analysis.selected.provider})
    assert (writing.selected.provider, analysis.selected.provider) == ("deepseek", "gemini")


def test_per_provider_token_attribution_after_failover(case, make_client):
    c = case("FAIL-24", "Token accounting", "failed primary call then successful backup",
             "failed call recorded with unknown tokens against the primary; tokens only on the backup", "direct chat")
    a = ScriptedProvider("gemini", models=("flash",), script={"flash": [err("provider_timeout", 504)]})
    b = ScriptedProvider("deepseek", models=("ds",))
    client = make_client(router_provider_priority="gemini,deepseek")
    client.app.state.registry._providers = {"gemini": a, "deepseek": b}
    client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    rows = [(r["provider"], r["total_tokens"]) for r in client.app.state.usage.calls("")]
    c.actual(rows)
    assert rows == [("gemini", None), ("deepseek", 3)]


# ---- cost arithmetic, checked against hand calculation ----

def price(model="m", inp=0.30, out=2.50, origin="entered", day="2026-01-01", provider="gemini"):
    return Price(provider=provider, model=model, input_per_mtok=inp, output_per_mtok=out, note="audit", origin=origin,
                 effective_from=day, created_at=day)


def row(i, o, t, model="m", provider="gemini", ts="2026-12-11T10:00:00+00:00", agent="writing", ex="e1"):
    return {"ts": ts, "execution_id": ex, "workflow": "agents", "agent": agent, "provider": provider, "model": model,
            "input_tokens": i, "output_tokens": o, "total_tokens": t}


@pytest.mark.parametrize("cid, label, call, expected", [
    ("COST-01", "input and output priced separately", row(1000, 200, 1200), (1000 * 0.30 + 200 * 2.50) / 1e6),
    ("COST-02", "total above input+output billed as output", row(1000, 200, 1500), (1000 * 0.30 + 500 * 2.50) / 1e6),
    ("COST-03", "no usage reported", row(None, None, None), None),
    ("COST-04", "output unknown, total unknown", row(1000, None, None), None),
])
def test_call_cost(case, cid, label, call, expected):
    c = case(cid, "Cost estimation", label, f"{expected}", "call_cost with 0.30/2.50 USD per million", kind="unit")
    got = call_cost(call, price())
    c.actual(f"{got}")
    assert got == pytest.approx(expected) if expected is not None else got is None


def test_price_dates_missing_price_aggregation_and_precision(case):
    c = case("COST-05", "Cost estimation", "dated prices, unpriced model, grouping and rounding",
             "price in force on the call day; unpriced calls counted, not zeroed; sums match hand calculation",
             "build_report on 4 calls", kind="unit")
    prices = [price(inp=1.0, out=2.0), price(inp=3.0, out=4.0, day="2026-12-01")]
    calls = [row(100, 10, 110, ts="2026-06-01T00:00:00+00:00", agent="router"), row(100, 10, 110),
             row(5, 5, 10, model="unpriced"), row(None, None, None)]
    report = build_report(calls, prices, [], "day", 0, None, datetime(2026, 12, 11, tzinfo=timezone.utc))
    totals = report["totals"]
    hand = round((100 * 1.0 + 10 * 2.0) / 1e6 + (100 * 3.0 + 10 * 4.0) / 1e6, 8)
    c.actual(totals)
    assert totals["estimated_cost"] == hand and totals["priced_calls"] == 2
    assert totals["calls_without_price"] == 1 and totals["calls_without_usage"] == 1 and totals["total_tokens"] == 230
    assert report["unpriced_models"] == ["gemini / unpriced"]
    assert price_for(prices, "gemini", "m", "2025-01-01") is None


@pytest.mark.parametrize("cid, label, calls, state", [
    ("COST-06", "budget under the warning level", [row(1_000_000, 0, 1_000_000)], "ok"),
    ("COST-07", "budget exceeded", [row(1_000_000, 0, 1_000_000)] * 4, "exceeded"),
    ("COST-08", "budget when nothing can be priced", [row(1, 1, 2, model="unpriced")], "unknown"),
    ("COST-09", "budget with a mix of priced and unpriced calls",
     [row(10, 0, 10), row(10 ** 9, 10 ** 9, 2 * 10 ** 9, model="unpriced")], "not ok"),
])
def test_budget_states(case, cid, label, calls, state):
    c = case(cid, "Budgets", label, f"state {state}" if state != "not ok" else
             "should not read 'ok' while a large call cannot be priced", "budget 1.00 USD per day, input price 0.30",
             kind="unit", bug="LIM-BUDGET" if cid == "COST-09" else "")
    report = build_report([dict(x) for x in calls], [price()], [{"period": "day", "amount": 1.0, "warn_percent": 80}],
                          "day", 0, None, datetime(2026, 12, 11, 12, tzinfo=timezone.utc))
    b = report["budgets"][0]
    c.actual({k: b[k] for k in ("state", "spent", "unpriced_calls", "percent")})
    assert b["state"] != "ok" if state == "not ok" else b["state"] == state


def test_execution_attribution_with_retry_revision_and_missing_usage(case, make_client):
    c = case("COST-10", "Token accounting", "a retry and a quality revision in one execution",
             "every attempt recorded per agent; run total equals the sum of reported calls; failed call unknown",
             "analysis times out once; quality rejects once")
    provider = AgentProvider(router=routing(analysis=True), analysis=[ProviderError(504, "provider_timeout", "x"), DEFAULTS["analysis"]],
                             writing="Answer", quality=[verdict(False), verdict(True)])
    client = make_client(provider, agent_retry_delay_seconds=0)
    client.app.state.orchestrator.search = FakeSearch()
    import time

    with client:
        eid = client.post("/api/executions", json={"workflow": "agents", "agents": {"query": "Explain TLS."}}).json()["execution_id"]
        for _ in range(500):
            s = client.get(f"/api/executions/{eid}").json()
            if s["status"] in ("completed", "failed"):
                break
            time.sleep(0.01)
        metrics = client.get(f"/api/executions/{eid}/metrics").json()
    reported = sum(r["total_tokens"] or 0 for r in metrics["calls"])
    c.actual({"status": s["status"], "calls": [(r["agent"], r["total_tokens"], r["outcome"]) for r in metrics["calls"]],
              "run_total": (s["usage"] or {}).get("total_tokens"), "sum": reported,
              "actual_cost": metrics["actual_cost"]})
    assert s["status"] == "completed" and len(metrics["calls"]) == len(provider.calls)
    assert s["usage"] is None or s["usage"]["total_tokens"] == reported
    assert metrics["actual_cost"] is None
