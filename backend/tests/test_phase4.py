"""Playground, agent performance, cost estimates and evaluations. MOCKED model and web search; the orchestrator,
privacy gate, router, history and usage ledger are the real code."""
import time
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.api.cost import build_report, call_cost
from app.providers.base import ProviderError
from app.schemas.cost import Price
from tests.agent_fakes import AgentProvider, verdict
from tests.test_agents_api import body, start_client, start, wait  # noqa: F401  (fixture)

CARD = "My card is 4111 1111 1111 1111"
TODAY = datetime.now(timezone.utc).date().isoformat()


def ran(client, query="What is HTTPS?", **extra):
    return wait(client, start(client, body(query, **extra))["execution_id"])


# ---- manual agent choice and the playground ------------------------------------------------------------------------

def test_chosen_agents_replace_the_router_and_stay_inside_the_registry(start_client):  # noqa: F811
    provider = AgentProvider()
    client = start_client(provider)
    done = ran(client, agents=["analysis"])
    assert done["status"] == "completed" and "router" not in provider.roles()
    assert done["result"]["selected_agents"] == ["analysis", "writing", "quality"]
    assert done["result"]["routing"]["source"] == "manual"
    research = ran(client, agents=["research"])
    assert research["result"]["selected_agents"][:2] == ["search", "research"]
    for bad in (["shell"], []):
        assert client.post("/api/executions", json=body(agents=bad)).status_code == 422


def test_prompt_versions_and_their_runs(start_client):  # noqa: F811
    client = start_client(AgentProvider())
    prompt = client.post("/api/prompts", json={"name": "TLS", "text": "Explain TLS.", "config": {"agents": ["analysis"]}})
    assert prompt.status_code == 201, prompt.text
    pid = prompt.json()["id"]
    versions = client.post(f"/api/prompts/{pid}/versions", json={"text": "Explain TLS briefly."}).json()["versions"]
    assert [v["version"] for v in versions] == [1, 2] and versions[0]["text"] == "Explain TLS."
    for v in versions:
        done = ran(client, v["text"], origin="playground", prompt_version_id=v["id"])
        assert done["status"] == "completed"
    runs = client.get(f"/api/prompts/{pid}/runs").json()["runs"]
    assert [r["version"] for r in runs] == [2, 1]
    assert runs[0]["response"] and runs[0]["quality_status"] == "approved" and runs[0]["usage"]["total_tokens"] > 0
    assert {e["source"] for e in client.get("/api/executions").json()["executions"]} == {"playground"}
    assert [p["id"] for p in client.get("/api/prompts").json()["prompts"]] == [pid]
    stranger = TestClient(client.app, client=("192.168.1.9", 1), raise_server_exceptions=False)
    assert stranger.get("/api/prompts").json()["prompts"] == []
    assert stranger.get(f"/api/prompts/{pid}/runs").status_code == 404


def test_saving_a_prompt_uses_the_privacy_gate_and_validates_options(start_client):  # noqa: F811
    client = start_client(AgentProvider())
    assert client.post("/api/prompts", json={"name": "x", "text": CARD}).status_code >= 400
    assert client.get("/api/prompts").json()["prompts"] == []
    bad = client.post("/api/prompts", json={"name": "x", "text": "hi", "config": {"agents": ["root"]}})
    assert bad.status_code == 422


# ---- agent performance ---------------------------------------------------------------------------------------------

def test_performance_counts_only_what_happened(start_client):  # noqa: F811
    provider = AgentProvider(quality=[verdict(False), verdict(), verdict()])
    client = start_client(provider)
    ran(client, agents=["analysis"])  # one rejection, one rewrite
    provider.script["analysis"] = [ProviderError(504, "provider_timeout", "slow")]
    ran(client, agents=["analysis"])
    report = client.get("/api/performance/agents").json()
    by = {a["agent_id"]: a for a in report["agents"]}
    assert report["executions"] == 2
    assert by["analysis"]["completed"] == 1 and by["analysis"]["failed"] == 1 and by["analysis"]["success_rate"] == 0.5
    assert by["analysis"]["timeouts"] >= 1 and by["analysis"]["failure_reasons"]
    assert by["writing"]["quality_revisions"] == 1 and by["quality"]["quality_revisions"] == 1
    assert by["search"]["runs"] == 0 and by["search"]["success_rate"] is None and by["search"]["average_tokens"] is None
    assert report["trend"] and not report["truncated"]
    assert client.get("/api/performance/agents", params={"since": "2999-01-01T00:00:00Z"}).json()["executions"] == 0
    assert client.get("/api/performance/agents", params={"source": "evaluation"}).json()["executions"] == 0


# ---- cost ------------------------------------------------------------------------------------------------------------

def call(model="m", inp=1000, out=500, total=1500, ts="2026-03-10T12:00:00+00:00", **extra):
    return {"provider": "gemini", "model": model, "input_tokens": inp, "output_tokens": out, "total_tokens": total,
            "ts": ts, "execution_id": "e", "workflow": "agents", "agent": "writing", **extra}


def price(day, inp=1.0, out=2.0, model="m"):
    return Price(provider="gemini", model=model, input_per_mtok=inp, output_per_mtok=out, note="n", effective_from=day,
                 origin="entered")


def test_cost_arithmetic_never_turns_unknown_into_zero():
    assert call_cost(call(), price("2026-01-01")) == (1000 * 1 + 500 * 2) / 1e6
    # thinking tokens appear only in the total: billed as output
    assert call_cost(call(total=2000), price("2026-01-01")) == (1000 * 1 + 1000 * 2) / 1e6
    assert call_cost(call(inp=None, out=None, total=None), price("2026-01-01")) is None
    assert call_cost(call(), None) is None
    report = build_report([call(inp=None, out=None, total=None), call(model="other")], [price("2026-01-01")], [
        {"period": "month", "amount": 1.0, "warn_percent": 80}], "day", 0, None, datetime(2026, 3, 11, tzinfo=timezone.utc))
    assert report["totals"]["estimated_cost"] is None
    assert report["totals"]["calls_without_usage"] == 1 and report["totals"]["calls_without_price"] == 1
    assert report["unpriced_models"] == ["gemini / other"] and report["budgets"][0]["state"] == "unknown"


def test_prices_apply_from_their_date_and_budgets_warn():
    prices = [price("2026-03-01", 1, 1), price("2026-03-11", 10, 10)]
    calls = [call(ts="2026-02-01T00:00:00+00:00"), call(), call(ts="2026-03-12T00:00:00+00:00")]
    report = build_report(calls, prices, [{"period": "month", "amount": 0.018, "warn_percent": 80},
                                          {"period": "day", "amount": 0.001, "warn_percent": 80}],
                          "month", 0, None, datetime(2026, 3, 12, 6, tzinfo=timezone.utc))
    assert report["totals"]["priced_calls"] == 2 and report["totals"]["calls_without_price"] == 1  # before any price
    assert abs(report["totals"]["estimated_cost"] - (1500 + 15000) / 1e6) < 1e-12
    assert [g["key"] for g in report["trend"]] == ["2026-02-01", "2026-03-01"]
    assert [b["state"] for b in report["budgets"]] == ["warning", "exceeded"]


def test_cost_api(start_client):  # noqa: F811
    client = start_client(AgentProvider())
    ran(client, agents=["analysis"])
    empty = client.get("/api/cost").json()
    assert empty["prices"] == [] and empty["totals"]["estimated_cost"] is None and empty["totals"]["model_calls"] >= 3
    entry = {"provider": "gemini", "model": "test-model", "input_per_mtok": 1, "output_per_mtok": 2,
             "note": "test price", "effective_from": TODAY}
    priced = client.post("/api/cost/prices", json=entry).json()
    assert priced["totals"]["estimated_cost"] > 0 and priced["totals"]["calls_without_price"] == 0
    assert {g["key"] for g in priced["by_agent"]} >= {"analysis", "writing", "quality"}
    budget = client.post("/api/cost/budgets", json={"period": "day", "amount": 100}).json()["budgets"]
    assert budget[0]["state"] == "ok"
    assert client.post("/api/cost/budgets", json={"period": "day", "amount": 0}).json()["budgets"] == []
    assert client.post("/api/cost/prices", json={**entry, "effective_from": "2026-13-40"}).status_code == 422
    stranger = TestClient(client.app, client=("192.168.1.9", 1), raise_server_exceptions=False)
    assert stranger.post("/api/cost/prices", json=entry).status_code == 403


# ---- evaluations -----------------------------------------------------------------------------------------------------

def finished_run(client, run_id):
    for _ in range(2000):
        run = client.get(f"/api/evaluations/runs/{run_id}").json()
        if run["status"] != "running":
            return run
        time.sleep(0.01)
    raise AssertionError("evaluation did not finish")


def dataset(client, **extra):
    r = client.post("/api/evaluations/datasets", json={"name": "d", "cases": [
        {"question": "What is HTTPS?", "expected": "FINAL DRAFT encryption", "must_include": ["final-draft", "absent phrase"]},
        {"question": "What is TLS?"}], **extra})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_evaluation_runs_every_case_through_the_agents(start_client):  # noqa: F811
    provider = AgentProvider()
    client = start_client(provider)
    ds = dataset(client)
    started = client.post(f"/api/evaluations/datasets/{ds}/runs", json={"label": "first", "agents": ["analysis"]})
    assert started.status_code == 202, started.text
    run = finished_run(client, started.json()["id"])
    assert run["status"] == "completed" and run["summary"]["completed"] == 2 and "judge" not in provider.roles()
    first, second = run["results"]
    assert first["missing_phrases"] == ["absent phrase"] and first["must_include_found"] == 1
    assert 0 < first["reference_term_overlap"] < 1 and second["reference_term_overlap"] is None
    assert run["summary"]["cases_passing_required_phrases"] == 0 and run["summary"]["agents"]["analysis"]["runs"] == 2
    assert first["judgement"] is None and run["summary"]["judged"] == 0
    assert client.get(f"/api/executions/{first['execution_id']}").json()["status"] == "completed"

    judged = client.post(f"/api/evaluations/datasets/{ds}/runs",
                         json={"label": "judged", "model_assisted": True, "agents": ["analysis"]}).json()
    judged = finished_run(client, judged["id"])
    assert provider.roles().count("judge") == 2
    assert judged["results"][0]["judgement"]["relevance"] == 4
    assert judged["summary"]["average_judgement"]["factual_consistency"] is None
    assert [r["label"] for r in client.get(f"/api/evaluations/datasets/{ds}/runs").json()["runs"]] == ["judged", "first"]
    stranger = TestClient(client.app, client=("192.168.1.9", 1), raise_server_exceptions=False)
    assert stranger.get(f"/api/evaluations/runs/{run['id']}").status_code == 404
    assert stranger.get("/api/evaluations/datasets").json()["datasets"] == []


def test_evaluation_can_be_cancelled_and_only_one_runs_at_a_time(start_client):  # noqa: F811
    import threading

    gate = threading.Event()
    client = start_client(AgentProvider(writing=[("wait", gate, "LATE")]))
    ds = dataset(client)
    run_id = client.post(f"/api/evaluations/datasets/{ds}/runs", json={"label": "a", "agents": ["analysis"]}).json()["id"]
    assert client.post(f"/api/evaluations/datasets/{ds}/runs", json={"label": "b"}).status_code == 409
    time.sleep(0.2)
    assert client.post(f"/api/evaluations/runs/{run_id}/cancel").json()["status"] == "cancelled"
    gate.set()
    assert finished_run(client, run_id)["status"] == "cancelled"
    assert [e["status"] for e in client.get("/api/executions").json()["executions"]] == ["cancelled"]


def test_dataset_text_passes_the_privacy_gate(start_client):  # noqa: F811
    client = start_client(AgentProvider())
    r = client.post("/api/evaluations/datasets", json={"name": "d", "cases": [{"question": "q", "expected": CARD}]})
    assert r.status_code >= 400 and client.get("/api/evaluations/datasets").json()["datasets"] == []


# ---- evaluating an execution that already ran (voice agent) ----------------------------------------------------------

def test_an_existing_execution_can_be_evaluated_without_rerunning_it(start_client):  # noqa: F811
    provider = AgentProvider()
    client = start_client(provider)
    done = ran(client, agents=["analysis"])
    calls_before = len(provider.roles())
    plain = client.post(f"/api/evaluations/executions/{done['execution_id']}", json={"model_assisted": False})
    assert plain.status_code == 200, plain.text
    result = plain.json()
    assert result["execution_id"] == done["execution_id"] and result["status"] == "completed"
    assert result["response"] == done["result"]["response"] and result["judgement"] is None
    assert len(provider.roles()) == calls_before  # deterministic checks only: no provider call
    judged = client.post(f"/api/evaluations/executions/{done['execution_id']}", json={"model_assisted": True}).json()
    assert provider.roles().count("judge") == 1 and judged["judgement"]["relevance"] == 4
    assert len(provider.roles()) == calls_before + 1 and len(client.get("/api/executions").json()["executions"]) == 1
    stranger = TestClient(client.app, client=("192.168.1.9", 1), raise_server_exceptions=False)
    assert stranger.post(f"/api/evaluations/executions/{done['execution_id']}", json={}).status_code == 404
    assert client.post("/api/evaluations/executions/exec_missing", json={}).status_code == 404
