"""Per-execution metrics and the log kinds the Chat panel filters on. SIMULATED model and search: no real provider."""
from datetime import date

from app.providers.base import ProviderError
from tests.agent_fakes import AgentProvider, routing
from tests.research_fakes import FakeSearch, result
from tests.test_agents_api import run, start_client  # noqa: F401  (fixture)

PRICE = {"provider": "gemini", "model": "test-model", "input_per_mtok": 1, "output_per_mtok": 2,
         "note": "test price", "effective_from": date.today().isoformat()}


def metrics(client, execution_id):
    response = client.get(f"/api/executions/{execution_id}/metrics")
    assert response.status_code == 200, response.text
    return response.json()


def test_metrics_are_the_recorded_calls_and_cost_needs_a_price(start_client):  # noqa: F811
    client = start_client(AgentProvider(router=routing(analysis=True)))
    done = run(client)
    before = metrics(client, done["execution_id"])
    assert before["totals"]["total_tokens"] == done["usage"]["total_tokens"]
    assert before["totals"]["model_calls"] == len(before["calls"]) == 4  # router, analysis, writing, quality
    assert before["actual_cost"] is None and before["totals"]["estimated_cost"] is None and before["alternatives"] == []
    assert before["models"][0]["context_window"] is None and before["models"][0]["largest_input_tokens"] > 0

    client.post("/api/cost/prices", json=PRICE)
    after = metrics(client, done["execution_id"])
    expected = sum((c["input_tokens"] * 1 + max(c["output_tokens"], c["total_tokens"] - c["input_tokens"]) * 2) / 1e6
                   for c in after["calls"])
    assert abs(after["actual_cost"] - expected) < 1e-9
    assert abs(sum(g["estimated_cost"] for g in after["by_agent"]) - expected) < 1e-9
    assert {g["key"] for g in after["by_agent"]} == {"router", "analysis", "writing", "quality"}


def test_a_call_without_usage_keeps_the_actual_cost_unknown(start_client):  # noqa: F811
    failure = ProviderError(429, "rate_limited", "slow down")
    client = start_client(AgentProvider(router=routing(analysis=True), analysis=[failure, '{"summary": "ok", '
                          '"requirements": [], "points": [], "recommendation": null, "limitations": []}']),
                          agent_retry_delay_seconds=0)
    client.post("/api/cost/prices", json=PRICE)
    done = run(client)
    found = metrics(client, done["execution_id"])
    assert any(c["outcome"] == "rate_limited" and c["cost"] is None for c in found["calls"])
    assert found["actual_cost"] is None and found["totals"]["estimated_cost"] > 0


def test_context_window_comes_from_configuration(start_client):  # noqa: F811
    client = start_client(AgentProvider(), model_profiles={"test-model": {"context_window": 1000}})
    assert metrics(client, run(client)["execution_id"])["models"][0]["context_window"] == 1000


def test_unknown_execution_is_not_found(start_client):  # noqa: F811
    client = start_client(AgentProvider())
    assert client.get("/api/executions/exec_nope/metrics").status_code == 404


def test_log_lines_say_what_they_are_about_and_carry_no_content(start_client):  # noqa: F811
    search = FakeSearch([result(1)])
    client = start_client(AgentProvider(router=routing(search=True)), search=search)
    done = run(client, "What is HTTPS?")
    logs = done["logs"]
    kinds = {log["kind"] for log in logs}
    assert {"step", "model", "tool", "success", "info"} <= kinds
    messages = " | ".join(log["message"] for log in logs)
    assert "Calling tavily/search" in messages and "Tavily returned 1 results, 1 used" in messages
    assert "Review: approved" in messages and "used" in messages and "tokens" in messages
    assert "What is HTTPS?" not in messages and "FINAL-DRAFT" not in messages
