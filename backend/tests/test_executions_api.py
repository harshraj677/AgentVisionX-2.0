"""Execution graph end to end: HTTP API + WebSocket over the REAL ChatService / ResearchService pipelines. Only the
external services (AI provider, web search, JWKS) are fakes. Privacy detection is the real local engine."""
import asyncio
import threading
import time

import pytest
from fastapi.routing import APIWebSocketRoute
from starlette.websockets import WebSocketDisconnect

from app.api.executions import ws_router
from app.providers.base import ProviderError
from app.research.tavily import ResearchError
from tests.auth_fakes import KEY_A, FakeJwks, bearer, install_fake_jwks, oidc_settings, token
from tests.conftest import OK_RESULT, FakeProvider
from tests.helpers import reply
from tests.research_fakes import FakeSearch
from tests.test_executions_unit import CHAT_NODES, RESEARCH_NODES

SECRET = "AIzaSyA1234567890abcdefghijklmnopqrstuv"  # shaped like a Google API key; not a real one


def chat_body(text="What is HTTPS?", **extra):
    return {"workflow": "chat", "chat": {"messages": [{"role": "user", "content": text}], **extra}}


def research_body(question="What is HTTPS?"):
    return {"workflow": "research", "research": {"question": question}}


class GatedProvider(FakeProvider):
    """Blocks inside generate() until released, so a test can observe a genuinely running execution."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.entered = threading.Event()
        self.release = threading.Event()

    async def generate(self, messages, model, system=None):
        self.entered.set()
        while not self.release.is_set():
            await asyncio.sleep(0.005)
        return await super().generate(messages, model, system)


@pytest.fixture
def start_client(make_client):
    """A client whose event loop stays alive between requests, as a real server's does."""
    opened = []

    def _start(provider=None, **settings):
        client = make_client(provider if provider is not None else FakeProvider(OK_RESULT), **settings)
        client.__enter__()
        opened.append(client)
        return client

    yield _start
    for client in opened:
        client.__exit__(None, None, None)


def start(client, body, **kw):
    r = client.post("/api/executions", json=body, **kw)
    assert r.status_code == 202, r.text
    return r.json()


def finished(client, execution_id, **kw):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        s = client.get(f"/api/executions/{execution_id}", **kw).json()
        if s["status"] in ("completed", "failed"):
            return s
        time.sleep(0.01)
    raise AssertionError("execution did not finish")


def run(client, body):
    return finished(client, start(client, body)["execution_id"])


def statuses(snapshot):
    return {n["id"]: n["status"] for n in snapshot["nodes"]}


def node(snapshot, node_id):
    return next(n for n in snapshot["nodes"] if n["id"] == node_id)


def drain(ws):
    """All messages until the server closes; returns (messages, close_code)."""
    messages = []
    while True:
        try:
            messages.append(ws.receive_json())
        except WebSocketDisconnect as closed:
            return messages, closed.code


# ---- success -----------------------------------------------------------------------------------------------------------

def test_starting_returns_a_running_graph_immediately_with_a_new_id(start_client):
    provider = GatedProvider(result=OK_RESULT)
    client = start_client(provider)
    first = start(client, chat_body())
    assert first["status"] == "running" and first["started_at"] and first["completed_at"] is None
    assert [n["id"] for n in first["nodes"]] == CHAT_NODES and len(first["edges"]) == 4
    assert set(statuses(first).values()) == {"pending"}
    second = start(client, chat_body())
    assert first["execution_id"] != second["execution_id"]
    provider.release.set()
    assert finished(client, first["execution_id"])["status"] == "completed"


def test_the_graph_reflects_the_real_position_of_the_pipeline_while_it_runs(start_client):
    provider = GatedProvider(result=OK_RESULT)
    client = start_client(provider)
    execution_id = start(client, chat_body())["execution_id"]
    assert provider.entered.wait(20)
    s = client.get(f"/api/executions/{execution_id}").json()
    assert statuses(s) == {
        "query_input": "completed", "input_privacy": "completed", "context_analysis": "completed",
        "response_generation": "running", "response_check": "pending",
    }
    assert s["status"] == "running" and s["current_node_id"] == "response_generation" and s["result"] is None
    # Time passing alone must never advance a node: the provider has not answered.
    time.sleep(0.3)
    again = client.get(f"/api/executions/{execution_id}").json()
    assert statuses(again) == statuses(s) and again["last_seq"] == s["last_seq"]
    provider.release.set()
    done = finished(client, execution_id)
    assert set(statuses(done).values()) == {"completed"}
    assert node(done, "response_generation")["duration_ms"] >= 300  # measured, includes the real wait


def test_a_successful_chat_records_real_inputs_outputs_timing_usage_and_result(start_client):
    provider = FakeProvider(OK_RESULT)
    client = start_client(provider)
    s = run(client, chat_body())
    assert (s["status"], s["error"], s["current_node_id"], s["query"]) == ("completed", None, None, "What is HTTPS?")
    assert set(statuses(s).values()) == {"completed"} and {e["status"] for e in s["edges"]} == {"completed"}
    for n in s["nodes"]:
        assert n["started_at"] <= n["completed_at"] and n["duration_ms"] >= 0 and n["input"] is not None and n["output"]
    assert [n["started_at"] for n in s["nodes"]] == sorted(n["started_at"] for n in s["nodes"])
    assert s["duration_ms"] >= 0 and s["started_at"] <= s["completed_at"]
    assert node(s, "context_analysis")["output"]["planned_model"] == "gemini/test-model"
    assert node(s, "response_generation")["output"]["attempts"] == [
        {"provider": "gemini", "model": "test-model", "outcome": "success"}]
    assert node(s, "response_check")["output"]["reply"] == "Hello!"
    assert s["usage"] == node(s, "response_generation")["usage"] == {
        "input_tokens": 3, "output_tokens": 2, "total_tokens": 5, "source": "provider"}
    assert s["result"]["message"] == {"role": "assistant", "content": "Hello!"}
    assert s["result"]["metadata"]["usage"]["total_tokens"] == 5
    assert provider.calls == 1
    messages = [log["message"] for log in s["logs"]]
    assert "Calling gemini/test-model" in messages and messages[-1] == "Execution completed"


def test_the_execution_result_has_the_same_shape_as_the_direct_chat_endpoint(start_client):
    client = start_client()
    direct = client.post("/api/chat", json=chat_body()["chat"]).json()
    result = run(client, chat_body())["result"]
    assert result.keys() == direct.keys() and result["metadata"].keys() == direct["metadata"].keys()
    assert result["message"] == direct["message"]


def test_graph_and_logs_endpoints_match_the_snapshot(start_client):
    client = start_client()
    s = run(client, chat_body())
    graph = client.get(f"/api/executions/{s['execution_id']}/graph").json()
    assert [(n["id"], n["status"]) for n in graph["nodes"]] == [(n["id"], n["status"]) for n in s["nodes"]]
    assert graph["edges"] == s["edges"] and graph["last_seq"] == s["last_seq"] and graph["status"] == "completed"
    assert {u["name"] for u in graph["unavailable_stages"]} == {"Retrieval", "Reasoning"}
    assert "input" not in graph["nodes"][0]
    logs = client.get(f"/api/executions/{s['execution_id']}/logs").json()
    assert logs == {"execution_id": s["execution_id"], "logs": s["logs"]}


def test_research_runs_its_real_retrieval_and_citation_nodes(start_client):
    client = start_client(FakeProvider(reply("HTTPS encrypts traffic [1].", "test-model")))
    search = FakeSearch()
    client.app.state.research.search = search
    s = run(client, research_body())
    assert [n["id"] for n in s["nodes"]] == RESEARCH_NODES and set(statuses(s).values()) == {"completed"}, s
    assert len(search.calls) == 1
    retrieval = node(s, "retrieval")["output"]
    assert retrieval["sources_used"] == 2 and retrieval["domains"] == ["example1.org", "example2.org"]
    assert node(s, "citation_check")["output"]["cited_source_ids"] == [1]
    assert s["result"]["answer"] == "HTTPS encrypts traffic [1]." and len(s["result"]["sources"]) == 2


# ---- failure -----------------------------------------------------------------------------------------------------------

def test_a_provider_error_fails_the_generation_node_and_skips_what_did_not_run(start_client):
    provider = FakeProvider(error=ProviderError(504, "provider_timeout", "Gemini did not respond in time."))
    s = run(start_client(provider), chat_body())
    assert statuses(s) == {
        "query_input": "completed", "input_privacy": "completed", "context_analysis": "completed",
        "response_generation": "failed", "response_check": "skipped",
    }
    assert s["status"] == "failed" and s["result"] is None and s["usage"] is None
    assert (s["error"]["code"], s["error"]["status_code"]) == ("provider_timeout", 504)
    assert s["error"]["details"]["routing"]["attempts"][0]["outcome"] == "provider_timeout"
    assert node(s, "response_generation")["error"] == {"code": "provider_timeout", "message": "Gemini did not respond in time."}
    assert node(s, "response_check")["output"] is None and node(s, "response_check")["started_at"] is None
    assert any(log["level"] == "ERROR" and log["node_id"] == "response_generation" for log in s["logs"])
    assert "Execution completed" not in [log["message"] for log in s["logs"]]


def test_a_privacy_block_stops_before_any_provider_and_never_stores_the_secret(start_client):
    provider = FakeProvider(OK_RESULT)
    client = start_client(provider)
    started = start(client, chat_body(f"my key is {SECRET}"))
    s = finished(client, started["execution_id"])
    assert statuses(s)["input_privacy"] == "failed" and statuses(s)["response_generation"] == "skipped"
    assert s["error"]["code"] in ("privacy_blocked", "privacy_redaction_required")
    assert provider.calls == 0 and s["query"] is None
    assert SECRET not in client.get(f"/api/executions/{s['execution_id']}").text
    assert SECRET not in str(started)


def test_a_secret_in_the_reply_never_reaches_any_node_event_or_log(start_client):
    client = start_client(FakeProvider(reply(f"Use this key: {SECRET}", "test-model")))
    execution_id = start(client, chat_body())["execution_id"]
    s = finished(client, execution_id)
    assert s["status"] == "completed" and SECRET not in str(s)
    with client.websocket_connect(f"/api/executions/{execution_id}/ws") as ws:
        messages, _ = drain(ws)
    assert SECRET not in str(messages)
    assert node(s, "response_check")["output"]["status"] == "redacted"


def test_a_withheld_reply_fails_the_safety_check_node(start_client):
    client = start_client(FakeProvider(reply(f"key {SECRET}", "test-model")), response_privacy_mode="block")
    s = run(client, chat_body())
    assert statuses(s)["response_generation"] == "completed" and statuses(s)["response_check"] == "failed"
    assert s["status"] == "failed" and s["error"]["code"] == "response_privacy_blocked"
    assert s["result"] is None and SECRET not in str(s)


@pytest.mark.parametrize("body, settings, code, failed", [
    (chat_body(model="nope"), {}, "model_not_eligible", "context_analysis"),
    (chat_body("x" * 50), {"max_message_chars": 10}, "message_too_long", "query_input"),
])
def test_pipeline_rejections_fail_the_node_that_rejected(start_client, body, settings, code, failed):
    s = run(start_client(**settings), body)
    assert s["error"]["code"] == code and statuses(s)[failed] == "failed"
    ids = CHAT_NODES
    assert all(statuses(s)[i] == "completed" for i in ids[: ids.index(failed)])
    assert all(statuses(s)[i] == "skipped" for i in ids[ids.index(failed) + 1:])


@pytest.mark.parametrize("search, code", [
    (FakeSearch(error=ResearchError(504, "research_timeout", "Search timed out.")), "research_timeout"),
    (FakeSearch(results=[]), "research_no_sources"),
])
def test_a_failed_search_fails_retrieval_and_never_calls_the_model(start_client, search, code):
    provider = FakeProvider(OK_RESULT)
    client = start_client(provider)
    client.app.state.research.search = search
    s = run(client, research_body())
    assert s["error"]["code"] == code and statuses(s)["retrieval"] == "failed" and provider.calls == 0
    assert [statuses(s)[i] for i in RESEARCH_NODES[4:]] == ["skipped"] * 3


def test_an_unexpected_crash_is_reported_without_internal_detail(start_client):
    class Crashing(FakeProvider):
        async def generate(self, messages, model, system=None):
            raise RuntimeError("password=hunter2 at /internal/path")

    s = run(start_client(Crashing()), chat_body())
    assert s["status"] == "failed" and s["error"] == {
        "code": "internal_error", "message": "An unexpected server error occurred.", "status_code": 500, "details": None}
    assert "hunter2" not in str(s) and statuses(s)["response_generation"] == "failed"


def test_an_execution_that_takes_too_long_times_out(start_client):
    provider = GatedProvider(result=OK_RESULT)  # never released
    s = run(start_client(provider, execution_timeout_seconds=1.5), chat_body())
    assert s["status"] == "failed" and s["error"]["code"] == "execution_timeout"
    assert statuses(s)["response_generation"] == "failed" and statuses(s)["response_check"] == "skipped"


def test_shutdown_fails_running_executions(make_client):
    provider = GatedProvider(result=OK_RESULT)
    client = make_client(provider)
    with client:
        execution_id = start(client, chat_body())["execution_id"]
        assert provider.entered.wait(20)
    state = client.app.state.executions.store.get(execution_id, None).recorder.state
    assert state.status == "failed" and state.error.code == "execution_cancelled"


# ---- request validation ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("body", [
    {}, {"workflow": "agents"}, {"workflow": "chat"}, {"workflow": "chat", "chat": {"messages": []}},
    {"workflow": "research", "chat": chat_body()["chat"]},
])
def test_invalid_start_requests_are_rejected_without_creating_anything(start_client, body):
    client = start_client()
    r = client.post("/api/executions", json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"
    assert len(client.app.state.executions.store) == 0


@pytest.mark.parametrize("suffix", ["", "/graph", "/logs"])
@pytest.mark.parametrize("execution_id", ["exec_does_not_exist", "abc", "exec_" + "f" * 32])
def test_unknown_execution_ids_return_404(start_client, suffix, execution_id):
    r = start_client().get(f"/api/executions/{execution_id}{suffix}")
    assert r.status_code == 404 and r.json()["error"]["code"] == "execution_not_found"


def test_too_many_running_executions_are_refused(start_client):
    provider = GatedProvider(result=OK_RESULT)
    client = start_client(provider, execution_max_active=1)
    start(client, chat_body())
    r = client.post("/api/executions", json=chat_body())
    assert r.status_code == 429 and r.json()["error"]["code"] == "too_many_executions"
    provider.release.set()


def test_polling_does_not_use_the_expensive_rate_budget_but_starting_does(start_client):
    client = start_client(rate_limit_enabled=True, rate_limit_ip_expensive_per_minute=2)
    execution_id = start(client, chat_body())["execution_id"]
    assert all(client.get(f"/api/executions/{execution_id}").status_code == 200 for _ in range(10))
    start(client, chat_body())
    assert client.post("/api/executions", json=chat_body()).status_code == 429


# ---- WebSocket ---------------------------------------------------------------------------------------------------------

def test_live_events_arrive_in_order_and_rebuild_the_final_graph(start_client):
    provider = GatedProvider(result=OK_RESULT)
    client = start_client(provider)
    execution_id = start(client, chat_body())["execution_id"]
    assert provider.entered.wait(20)
    with client.websocket_connect(f"/api/executions/{execution_id}/ws") as ws:
        first = ws.receive_json()
        assert first["type"] == "snapshot" and first["snapshot"]["current_node_id"] == "response_generation"
        provider.release.set()
        messages, code = drain(ws)
    assert code == 1000
    events = [m["event"] for m in messages if m["type"] == "event"]
    base = first["snapshot"]["last_seq"]
    assert [e["seq"] for e in events] == list(range(base + 1, base + 1 + len(events)))  # nothing lost or duplicated
    assert [(e["event_type"], e["node_id"]) for e in events if e["event_type"] != "node.log"] == [
        ("node.completed", "response_generation"), ("node.started", "response_check"),
        ("node.completed", "response_check"), ("execution.completed", None)]
    assert all(e["execution_id"] == execution_id and e["event_id"] and e["timestamp"] for e in events)
    final = finished(client, execution_id)
    assert events[-1]["seq"] == final["last_seq"] and events[-1]["data"]["execution"]["result"] == final["result"]


def test_failure_events_are_delivered(start_client):
    provider = GatedProvider(error=ProviderError(502, "provider_error", "Provider failed."))
    client = start_client(provider)
    execution_id = start(client, chat_body())["execution_id"]
    assert provider.entered.wait(20)
    with client.websocket_connect(f"/api/executions/{execution_id}/ws") as ws:
        ws.receive_json()
        provider.release.set()
        messages, _ = drain(ws)
    kinds = [(m["event"]["event_type"], m["event"]["node_id"]) for m in messages if m["type"] == "event"]
    for expected in [("node.failed", "response_generation"), ("node.skipped", "response_check"),
                     ("node.log", "response_generation"), ("execution.failed", None)]:
        assert expected in kinds


def test_connecting_late_gets_the_final_snapshot_and_a_normal_close(start_client):
    client = start_client()
    s = run(client, chat_body())
    with client.websocket_connect(f"/api/executions/{s['execution_id']}/ws") as ws:
        messages, code = drain(ws)
    assert code == 1000 and messages == [{"type": "snapshot", "snapshot": s}]


def test_disconnecting_does_not_disturb_the_execution_and_cleans_up(start_client):
    provider = GatedProvider(result=OK_RESULT)
    client = start_client(provider)
    execution_id = start(client, chat_body())["execution_id"]
    record = client.app.state.executions.store.get(execution_id, None)
    with client.websocket_connect(f"/api/executions/{execution_id}/ws") as ws:
        ws.receive_json()
        assert len(record.subscribers) == 1
    deadline = time.monotonic() + 5
    while record.subscribers and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not record.subscribers
    provider.release.set()
    assert finished(client, execution_id)["status"] == "completed"


def test_each_socket_only_receives_its_own_execution(start_client):
    provider = GatedProvider(result=OK_RESULT)
    client = start_client(provider)
    a, b = start(client, chat_body())["execution_id"], start(client, chat_body())["execution_id"]
    with client.websocket_connect(f"/api/executions/{a}/ws") as ws:
        first = ws.receive_json()
        provider.release.set()
        messages, _ = drain(ws)
    assert first["snapshot"]["execution_id"] == a
    assert {m["event"]["execution_id"] for m in messages if m["type"] == "event"} == {a} != {b}


def test_ping_is_answered_and_invalid_messages_are_rejected_then_closed(start_client):
    provider = GatedProvider(result=OK_RESULT)
    client = start_client(provider)
    execution_id = start(client, chat_body())["execution_id"]
    assert provider.entered.wait(20)
    with client.websocket_connect(f"/api/executions/{execution_id}/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}
        for bad in ["not json", "[1]", '{"type":"complete_node"}', "x" * 1000, '{"type":null}']:
            ws.send_text(bad)
            assert ws.receive_json()["code"] == "invalid_message"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 4400
    assert client.get(f"/api/executions/{execution_id}").json()["status"] == "running"  # clients cannot change state
    provider.release.set()


def test_an_unknown_execution_is_refused_with_a_reason(start_client):
    with start_client().websocket_connect("/api/executions/exec_nope/ws") as ws:
        messages, code = drain(ws)
    assert code == 4404 and messages[0]["code"] == "execution_not_found"


# ---- authentication ----------------------------------------------------------------------------------------------------

def test_every_websocket_route_is_the_authenticated_execution_stream():
    """A new socket route must be added here consciously, with its own authentication test."""
    assert [r.path for r in ws_router.routes if isinstance(r, APIWebSocketRoute)] == ["/api/executions/{execution_id}/ws"]


@pytest.fixture
def oidc(start_client):
    from app.main import create_app
    from fastapi.testclient import TestClient

    app = create_app(oidc_settings(rate_limit_enabled=False))
    app.state.registry._providers["gemini"] = FakeProvider(OK_RESULT)
    install_fake_jwks(app, FakeJwks(KEY_A))
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_in_oidc_mode_only_the_owner_can_read_or_stream_an_execution(oidc):
    mine, theirs = bearer(token(sub="user-a")), bearer(token(sub="user-b"))
    execution_id = start(oidc, chat_body(), headers=mine)["execution_id"]
    assert finished(oidc, execution_id, headers=mine)["status"] == "completed"
    for suffix in ["", "/graph", "/logs"]:
        r = oidc.get(f"/api/executions/{execution_id}{suffix}", headers=theirs)
        assert r.status_code == 404 and r.json()["error"]["code"] == "execution_not_found"
    for headers, expected in [({}, 4401), (bearer("garbage"), 4401), (theirs, 4404)]:
        with oidc.websocket_connect(f"/api/executions/{execution_id}/ws", headers=headers) as ws:
            messages, code = drain(ws)
        assert code == expected and all(m["type"] == "error" for m in messages)
    with oidc.websocket_connect(f"/api/executions/{execution_id}/ws", headers=mine) as ws:
        messages, code = drain(ws)
    assert code == 1000 and messages[0]["snapshot"]["execution_id"] == execution_id
