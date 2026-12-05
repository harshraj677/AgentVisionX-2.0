"""Multi-agent workflows end to end through HTTP + WebSocket. The orchestrator, router, privacy engine and all five
agents are the real code; only the model and the web search are fakes."""
import json
import threading
import time

import pytest

from app.providers.base import ProviderError
from app.research.tavily import ResearchError
from tests.agent_fakes import AgentProvider, routing, verdict
from tests.auth_fakes import KEY_A, FakeJwks, bearer, install_fake_jwks, oidc_settings, token
from tests.research_fakes import FakeSearch, result
from tests.test_executions_api import drain, finished, node, start, statuses

SECRET = "AIzaSyA1234567890abcdefghijklmnopqrstuv"  # shaped like a Google API key; not a real one
PIPELINE = ["query_input", "input_privacy", "agent_routing"]
ALL = dict(search=True, research=True, analysis=True)


@pytest.fixture
def start_client(make_client):
    opened = []

    def _start(provider, search=None, **settings):
        client = make_client(provider, **{"agent_retry_delay_seconds": 0, **settings})
        client.app.state.orchestrator.search = search or FakeSearch()
        client.__enter__()
        opened.append(client)
        return client

    yield _start
    for client in opened:
        client.__exit__(None, None, None)


def body(query="What is HTTPS?", **extra):
    return {"workflow": "agents", "agents": {"query": query, **extra}}


def run(client, query="What is HTTPS?"):
    return wait(client, start(client, body(query))["execution_id"])


def wait(client, execution_id):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        s = client.get(f"/api/executions/{execution_id}").json()
        if s["status"] in ("completed", "failed", "cancelled"):
            return s
        time.sleep(0.01)
    raise AssertionError("execution did not finish")


def agent_nodes(s):
    return [n["id"] for n in s["nodes"] if n["type"] == "agent"]


@pytest.mark.parametrize("flags, agents, calls, searches", [
    (dict(analysis=True), ["analysis", "writing", "quality"], ["router", "analysis", "writing", "quality"], 0),
    (dict(), ["writing", "quality"], ["router", "writing", "quality"], 0),
    (dict(search=True), ["search", "writing", "quality"], ["router", "writing", "quality"], 1),
    (dict(search=True, research=True), ["search", "research", "writing", "quality"],
     ["router", "research", "writing", "quality"], 1),
    (ALL, ["search", "research", "analysis", "writing", "quality"],
     ["router", "research", "analysis", "writing", "quality"], 1),
])
def test_only_the_selected_agents_really_run(start_client, flags, agents, calls, searches):
    provider, search = AgentProvider(router=routing(**flags), writing="Answer [1]" if searches else "Answer"), FakeSearch()
    s = run(start_client(provider, search))
    assert s["status"] == "completed", s["error"]
    assert [n["id"] for n in s["nodes"]] == [*PIPELINE, *(f"agent_{a}" for a in agents), "final_response"]
    assert set(statuses(s).values()) == {"completed"}
    assert provider.roles() == calls and len(search.calls) == searches
    assert s["result"]["selected_agents"] == agents and s["orchestration"]["selected_agents"] == agents
    assert s["result"]["quality"]["status"] == "approved" and not s["result"]["degraded"]


def test_real_outputs_pass_between_agents_and_only_to_dependents(start_client):
    provider = AgentProvider(router=routing(**ALL))
    page = "Evidence sentence number 1. " + "filler words here " * 40 + "END-OF-PAGE-MARKER"
    s = run(start_client(provider, FakeSearch(results=[result(1, content=page), result(2)])))
    assert "END-OF-PAGE-MARKER" in provider.prompt("research")
    assert "RESEARCH-FINDING [1]" in provider.prompt("analysis")  # the invented source 9 was dropped
    assert "[9]" not in provider.prompt("analysis")
    writing = provider.prompt("writing")
    assert "RESEARCH-FINDING" in writing and "ANALYSIS-POINT" in writing
    assert "FINAL-DRAFT" in provider.prompt("quality")
    assert node(s, "agent_research")["output"]["invalid_source_ids_removed"] == 1
    assert node(s, "agent_writing")["input"]["upstream_agents"] == ["search", "research", "analysis"]
    assert node(s, "agent_search")["input"]["upstream_agents"] == []
    assert s["result"]["sources"][0]["cited"] and "END-OF-PAGE-MARKER" not in json.dumps(s)  # page text stays server-side


def test_independent_agents_run_concurrently(start_client):
    provider = AgentProvider(router=routing(**ALL, uses_retrieved=False))
    provider.delay = {"research": 0.2, "analysis": 0.2}
    s = run(start_client(provider))
    spans = {role: (a, b) for role, a, b in provider.spans}
    assert spans["analysis"][0] < spans["research"][1] and spans["research"][0] < spans["analysis"][1]
    assert node(s, "agent_analysis")["depends_on"] == ["agent_routing"]
    assert spans["writing"][0] >= max(spans["research"][1], spans["analysis"][1])


def test_usage_is_summed_from_provider_reports_and_never_estimated(start_client):
    s = run(start_client(AgentProvider()))
    assert s["usage"]["total_tokens"] == 4 * 15 and node(s, "agent_writing")["usage"]["total_tokens"] == 15
    s = run(start_client(AgentProvider(usage=False)))
    assert s["usage"] is None and node(s, "agent_writing")["usage"] is None
    assert s["result"]["usage"] == {"input_tokens": None, "output_tokens": None, "total_tokens": None, "source": "unavailable"}


def test_a_rejected_draft_is_revised_and_reviewed_again(start_client):
    provider = AgentProvider(writing=["DRAFT-ONE", "DRAFT-TWO"], quality=[verdict(False), verdict(True)])
    s = run(start_client(provider))
    assert s["status"] == "completed" and s["result"]["response"] == "DRAFT-TWO"
    assert s["result"]["quality"]["status"] == "approved" and s["result"]["quality"]["revisions"] == 1
    assert agent_nodes(s)[-2:] == ["agent_writing_rev1", "agent_quality_rev1"]
    assert node(s, "final_response")["depends_on"] == ["agent_quality_rev1"]
    assert {(e["source"], e["target"]) for e in s["edges"]} >= {
        ("agent_quality", "agent_writing_rev1"), ("agent_quality_rev1", "final_response")}
    second = provider.prompt("writing", 1)
    assert "Say more." in second and "DRAFT-ONE" in second


def test_revision_is_bounded_and_the_rejection_is_reported(start_client):
    provider = AgentProvider(quality=verdict(False))
    s = run(start_client(provider, agent_max_revisions=2))
    assert provider.roles().count("writing") == 3 and provider.roles().count("quality") == 3
    assert s["status"] == "completed" and s["result"]["quality"]["status"] == "rejected"
    provider = AgentProvider(quality=verdict(False))
    s = run(start_client(provider, agent_max_revisions=0))
    assert provider.roles().count("writing") == 1 and not s["result"]["quality"]["approved"]


def test_a_failed_revision_keeps_the_previous_draft_and_its_rejection(start_client):
    provider = AgentProvider(writing=["DRAFT-ONE", ProviderError(502, "provider_bad_request", "x")], quality=verdict(False))
    s = run(start_client(provider))
    assert s["status"] == "completed" and s["result"]["response"] == "DRAFT-ONE"
    assert s["result"]["quality"]["status"] == "rejected" and s["result"]["degraded"]
    assert statuses(s)["agent_writing_rev1"] == "failed" and statuses(s)["agent_quality_rev1"] == "skipped"


def test_quality_cannot_approve_citations_to_sources_that_do_not_exist(start_client):
    provider = AgentProvider(router=routing(search=True), writing="Claim [7]")
    s = run(start_client(provider, agent_max_revisions=0))
    assert s["result"]["quality"]["status"] == "rejected"
    assert s["result"]["quality"]["review"]["citation_issues"]
    assert "[7]" not in s["result"]["response"]


def test_transient_failures_are_retried_and_visible(start_client):
    provider = AgentProvider(analysis=[ProviderError(504, "provider_timeout", "timed out"), AGENT_ANALYSIS])
    s = run(start_client(provider, router_fallback="off"))
    assert s["status"] == "completed" and node(s, "agent_analysis")["attempts"] == 2
    assert any("retrying after provider_timeout" in e["message"] for e in s["logs"])


AGENT_ANALYSIS = json.dumps({"summary": "ok", "points": ["p"]})


def test_invalid_model_output_is_retried_a_bounded_number_of_times(start_client):
    provider = AgentProvider(analysis="not json")
    s = run(start_client(provider, agent_max_retries=2))
    assert provider.roles().count("analysis") == 3
    assert s["status"] == "failed" and s["error"]["code"] == "agent_invalid_output" and s["result"] is None
    assert statuses(s)["agent_writing"] == "skipped" and statuses(s)["final_response"] == "skipped"


def test_errors_that_cannot_improve_are_not_retried(start_client):
    provider = AgentProvider(analysis=ProviderError(502, "provider_bad_request", "rejected"))
    s = run(start_client(provider, agent_max_retries=3))
    assert provider.roles().count("analysis") == 1 and s["error"]["code"] == "provider_bad_request"


def test_a_slow_agent_times_out(start_client):
    provider = AgentProvider()
    provider.delay = {"analysis": 5}
    s = run(start_client(provider, agent_timeout_seconds=0.3, agent_max_retries=0))
    assert s["status"] == "failed" and node(s, "agent_analysis")["error"]["code"] == "agent_timeout"


def test_the_whole_run_has_a_time_limit(start_client):
    provider = AgentProvider()
    provider.delay = {"analysis": 5}
    s = run(start_client(provider, orchestration_timeout_seconds=1))
    assert s["status"] == "failed" and s["error"]["code"] == "execution_timeout"
    assert not {"running", "queued", "pending"} & set(statuses(s).values())


def test_search_failure_skips_dependents_while_independent_analysis_finishes(start_client):
    provider = AgentProvider(router=routing(**ALL, uses_retrieved=False))
    search = FakeSearch(error=ResearchError(502, "research_auth_error", "bad key"))
    s = run(start_client(provider, search))
    assert s["status"] == "failed" and s["error"]["code"] == "research_auth_error"
    assert statuses(s) | {} == {**statuses(s), "agent_search": "failed", "agent_research": "skipped",
                                "agent_analysis": "completed", "agent_writing": "skipped", "agent_quality": "skipped"}
    assert "writing" not in provider.roles() and s["result"] is None


def test_empty_search_results_are_a_failure_not_an_invented_answer(start_client):
    s = run(start_client(AgentProvider(router=routing(search=True)), FakeSearch(results=[])))
    assert s["status"] == "failed" and s["error"]["code"] == "research_no_sources"


def test_a_failed_analysis_leaves_a_degraded_but_honest_answer_when_research_succeeded(start_client):
    provider = AgentProvider(router=routing(**ALL), analysis=ProviderError(502, "provider_bad_request", "x"))
    s = run(start_client(provider))
    assert s["status"] == "completed" and s["result"]["degraded"] and s["result"]["failed_agents"] == ["analysis"]
    assert "Unavailable upstream agents" in provider.prompt("writing")


def test_a_failed_review_marks_the_response_unverified(start_client):
    provider = AgentProvider(quality=ProviderError(502, "provider_bad_request", "x"))
    s = run(start_client(provider))
    assert s["status"] == "completed" and s["result"]["quality"] == {
        "status": "unverified", "approved": False, "revisions": 0, "review": None}


def test_a_failing_router_uses_labelled_fallback_rules(start_client):
    provider = AgentProvider(router="nonsense")
    s = run(start_client(provider), "Write a professional email requesting an internship.")
    assert s["status"] == "completed" and provider.roles().count("router") == 2
    assert s["result"]["routing"]["source"] == "fallback" and s["result"]["selected_agents"] == ["writing", "quality"]


def test_the_privacy_gate_runs_before_any_model_or_search_call(start_client):
    provider, search = AgentProvider(router=routing(search=True)), FakeSearch()
    s = run(start_client(provider, search), f"Use my key {SECRET}")
    assert s["status"] == "failed" and s["query"] is None and provider.calls == [] and search.calls == []
    assert SECRET not in json.dumps(s)


def test_agent_output_passes_the_response_privacy_policy(start_client):
    provider = AgentProvider(analysis=json.dumps({"summary": f"key {SECRET}", "points": ["p"]}), writing=f"key {SECRET}")
    s = run(start_client(provider))
    assert s["status"] == "completed" and SECRET not in json.dumps(s)
    assert all(SECRET not in prompt for _, prompt in provider.calls)


def test_a_long_query_searches_with_the_short_suggestion(start_client):
    search = FakeSearch()
    run(start_client(AgentProvider(router=routing(search=True)), search), "Tell me about HTTPS. " * 40)
    assert search.calls[0]["query"] == "test query"


# ---- cancellation -----------------------------------------------------------------------------------------------------

def test_cancelling_stops_the_work_and_leaves_nothing_running(start_client):
    gate = threading.Event()
    provider = AgentProvider(analysis=("wait", gate, AGENT_ANALYSIS))
    client = start_client(provider)
    execution_id = start(client, body())["execution_id"]
    assert provider.entered["analysis"].wait(20)
    r = client.post(f"/api/executions/{execution_id}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    s = r.json()
    assert statuses(s)["agent_analysis"] == "cancelled" and statuses(s)["agent_writing"] == "cancelled"
    gate.set()
    time.sleep(0.2)
    later = client.get(f"/api/executions/{execution_id}").json()
    assert later["last_seq"] == s["last_seq"] and "writing" not in provider.roles()
    assert client.post(f"/api/executions/{execution_id}/cancel").json()["last_seq"] == s["last_seq"]  # idempotent


def test_chat_executions_can_be_cancelled_too(start_client):
    gate = threading.Event()

    class Gated(AgentProvider):
        async def generate(self, messages, model, system=None):
            import asyncio
            self.entered["router"].set()
            while not gate.is_set():
                await asyncio.sleep(0.005)

    provider = Gated()
    client = start_client(provider)
    chat = {"workflow": "chat", "chat": {"messages": [{"role": "user", "content": "hi"}]}}
    execution_id = start(client, chat)["execution_id"]
    assert provider.entered["router"].wait(20)
    s = client.post(f"/api/executions/{execution_id}/cancel").json()
    assert s["status"] == "cancelled" and statuses(s)["response_generation"] == "cancelled"
    gate.set()


# ---- API and WebSocket ------------------------------------------------------------------------------------------------

def test_the_detail_endpoints(start_client):
    client = start_client(AgentProvider(router=routing(**ALL)))
    s = run(client)
    base = f"/api/executions/{s['execution_id']}"
    assert [a["id"] for a in client.get("/api/agents").json()["agents"]] == [
        "search", "research", "analysis", "writing", "quality"]
    plan = client.get(f"{base}/plan").json()["orchestration"]
    assert plan["routing"]["reasoning"] and len(plan["plan"]) == 5
    events = client.get(f"{base}/events").json()
    assert [e["seq"] for e in events["events"]] == list(range(1, s["last_seq"] + 1))
    assert client.get(f"{base}/events?after={s['last_seq'] - 1}").json()["events"][0]["event_type"] == "execution.completed"
    types = [e["event_type"] for e in events["events"]]
    for expected in ("orchestration.plan_created", "orchestration.started", "agent.queued", "agent.started",
                     "agent.completed", "agent.log", "quality.review_started", "quality.review_completed",
                     "orchestration.completed"):
        assert expected in types
    assert types.index("orchestration.completed") < types.index("execution.completed") == len(types) - 1
    assert len(client.get(f"{base}/agents").json()["agents"]) == 5
    detail = client.get(f"{base}/agents/search").json()
    assert detail["selected"] and detail["nodes"][0]["output"]["source_references"] and detail["logs"]
    assert client.get(f"{base}/agents/coding").json()["error"]["code"] == "agent_not_found"
    graph = client.get(f"{base}/graph").json()
    assert next(n for n in graph["nodes"] if n["id"] == "agent_research")["depends_on"] == ["agent_search"]


@pytest.mark.parametrize("payload", [
    {"workflow": "agents"}, body(""), {"workflow": "agents", "agents": {"query": "q", "max_sources": 99}},
    {"workflow": "agents", "agents": {"query": "q", "provider": "other"}},
])
def test_invalid_requests_are_refused(start_client, payload):
    assert start_client(AgentProvider()).post("/api/executions", json=payload).status_code == 422


def test_the_websocket_streams_every_event_in_order(start_client):
    gate = threading.Event()
    provider = AgentProvider(router=("wait", gate, routing(analysis=True)))
    client = start_client(provider)
    execution_id = start(client, body())["execution_id"]
    assert provider.entered["router"].wait(20)
    with client.websocket_connect(f"/api/executions/{execution_id}/ws") as ws:
        first = ws.receive_json()
        gate.set()
        messages, code = drain(ws)
    seqs = [m["event"]["seq"] for m in messages if m["type"] == "event"]
    assert code == 1000 and seqs == list(range(first["snapshot"]["last_seq"] + 1, seqs[-1] + 1))
    assert messages[-1]["event"]["event_type"] == "execution.completed"
    assert any(m["event"]["event_type"] == "orchestration.plan_created" for m in messages if m["type"] == "event")
    with client.websocket_connect(f"/api/executions/{execution_id}/ws") as ws:  # reconnect: the snapshot recovers
        assert ws.receive_json()["snapshot"]["status"] == "completed"


def test_another_user_cannot_see_or_cancel_an_execution(start_client, monkeypatch):
    client = start_client(AgentProvider(), auth_mode="oidc",
                          **{k: getattr(oidc_settings(), k) for k in ("auth_issuer", "auth_audience")})
    install_fake_jwks(client.app, FakeJwks(KEY_A))
    alice, bob = bearer(token(KEY_A, sub="auth0|alice")), bearer(token(KEY_A, sub="auth0|bob"))
    execution_id = start(client, body(), headers=alice)["execution_id"]
    finished(client, execution_id, headers=alice)
    base = f"/api/executions/{execution_id}"
    for path in ("", "/events", "/plan", "/agents", "/agents/writing", "/graph", "/logs"):
        assert client.get(base + path, headers=bob).status_code == 404, path
        assert client.get(base + path, headers=alice).status_code == 200, path
    assert client.post(f"{base}/cancel", headers=bob).status_code == 404
    with client.websocket_connect(f"{base}/ws", headers=bob) as ws:
        assert ws.receive_json()["code"] == "execution_not_found"


def test_context_carries_no_secrets(start_client):
    s = run(start_client(AgentProvider(), tavily_api_key="tvly-test-secret-value"))
    assert "tvly-test-secret-value" not in json.dumps(s)


def test_search_sources_are_validated(start_client):
    search = FakeSearch(results=[result(1, url="http://127.0.0.1/x"), result(2)])
    s = run(start_client(AgentProvider(router=routing(search=True)), search))
    assert [x["url"] for x in s["result"]["sources"]] == ["https://example2.org/article-2"]
