"""Phase 3 (agents) and Phase 4 (event lifecycle), in-process over HTTP + WebSocket."""
import json
import threading
import time

import pytest

from app.providers.base import ProviderError
from app.research.tavily import ResearchError
from app.schemas.execution import TERMINAL_EVENTS
from tests.agent_fakes import AgentProvider, routing, verdict
from tests.research_fakes import FakeSearch

ALL = dict(search=True, research=True, analysis=True)


@pytest.fixture
def app_with(make_client):
    opened = []

    def build(provider, search=None, **settings):
        client = make_client(provider, **{"agent_retry_delay_seconds": 0, **settings})
        client.app.state.orchestrator.search = search or FakeSearch()
        client.__enter__()
        opened.append(client)
        return client

    yield build
    for client in opened:
        client.__exit__(None, None, None)


def start(client, query="What is HTTPS?", **extra):
    return client.post("/api/executions", json={"workflow": "agents", "agents": {"query": query, **extra}})


def wait(client, eid, limit=20):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        s = client.get(f"/api/executions/{eid}").json()
        if s["status"] in ("completed", "failed", "cancelled"):
            return s
        time.sleep(0.01)
    raise AssertionError("did not finish")


def run(client, query="What is HTTPS?", **extra):
    return wait(client, start(client, query, **extra).json()["execution_id"])


def events_of(client, s):
    return client.get(f"/api/executions/{s['execution_id']}/events").json()["events"]


def check_log(events, snapshot) -> dict:
    """The integrity rules every execution log must satisfy."""
    seqs = [e["seq"] for e in events]
    assert seqs == list(range(1, len(events) + 1)), "sequence has a gap, duplicate or reordering"
    assert len({e["event_id"] for e in events}) == len(events), "duplicate event id"
    stamps = [e["timestamp"] for e in events]
    assert stamps == sorted(stamps), "timestamps go backwards"
    terminal = [e for e in events if e["event_type"] in TERMINAL_EVENTS]
    assert len(terminal) == 1 and events[-1] is terminal[0], "terminal event missing, repeated or not last"
    assert events[0]["event_type"] == "execution.started"
    began, ended = {}, {}
    for e in events:
        kind, _, verb = e["event_type"].partition(".")
        if kind in ("node", "agent") and e["node_id"]:
            if verb == "started":
                began[e["node_id"]] = e["seq"]
            elif verb in ("completed", "failed"):
                assert e["node_id"] in began, f"{e['node_id']} {verb} before it started"
                assert e["node_id"] not in ended, f"{e['node_id']} ended twice"
                ended[e["node_id"]] = e["seq"]
    for n in snapshot["nodes"]:
        assert n["status"] not in ("running", "queued", "pending"), f"{n['id']} left {n['status']}"
    assert snapshot["last_seq"] == len(events)
    return {"events": len(events), "terminal": terminal[0]["event_type"]}


# ---- selection, order, parallelism, context ----

@pytest.mark.parametrize("cid, label, query, flags, agents", [
    ("AGT-01", "simple question (writing + quality only)", "What is 2+2?", {}, ["writing", "quality"]),
    ("AGT-02", "technical question", "Explain TLS handshakes.", dict(analysis=True), ["analysis", "writing", "quality"]),
    ("AGT-03", "research question", "Research solid state batteries.", dict(search=True, research=True),
     ["search", "research", "writing", "quality"]),
    ("AGT-04", "comparison needing all five", "Compare the latest A and B.", ALL,
     ["search", "research", "analysis", "writing", "quality"]),
    ("AGT-05", "short ambiguous input", "Python?", {}, ["writing", "quality"]),
    ("AGT-06", "long input near the 8000 character limit", "Summarise this. " + "word " * 1500, dict(analysis=True),
     ["analysis", "writing", "quality"]),
])
def test_selection_and_final_answer(app_with, case, cid, label, query, flags, agents):
    c = case(cid, "Agent orchestration", label, f"agents {agents} run, answer returned, log consistent",
             "POST /api/executions with a scripted router decision")
    provider = AgentProvider(router=routing(**flags), writing="Answer [1]" if flags.get("search") else "Answer")
    client = app_with(provider)
    s = run(client, query)
    c.actual({"status": s["status"], "agents": (s["result"] or {}).get("selected_agents"), **check_log(events_of(client, s), s)})
    assert s["status"] == "completed" and s["result"]["selected_agents"] == agents and s["result"]["response"]


def test_single_agent_request(app_with, case):
    c = case("AGT-07", "Agent orchestration", "user restricts the run to writing",
             "only writing and quality run (both are mandatory); router model not called", "agents=['writing']")
    provider = AgentProvider()
    s = run(app_with(provider), agents=["writing"])
    c.actual({"status": s["status"], "model_calls": provider.roles()})
    assert s["status"] == "completed" and provider.roles() == ["writing", "quality"]


def test_dependency_order_parallel_branch_and_shared_context(app_with, case):
    c = case("AGT-08", "Agent orchestration", "dependency order, parallelism, shared context",
             "research and a retrieval-independent analysis overlap; writing starts after both and receives both outputs",
             "0.15 s delay on research and analysis; analysis_uses_retrieved_information=false")
    provider = AgentProvider(router=routing(search=True, research=True, analysis=True, uses_retrieved=False))
    provider.delay = {"research": 0.15, "analysis": 0.15}
    s = run(app_with(provider))
    span = {r: (a, b) for r, a, b in provider.spans}
    overlap = min(span["research"][1], span["analysis"][1]) - max(span["research"][0], span["analysis"][0])
    prompt = provider.prompt("writing")
    c.actual({"overlap_s": round(overlap, 3), "writing_sees_research": "RESEARCH-" in prompt,
              "writing_sees_analysis": "ANALYSIS-" in prompt})
    assert s["status"] == "completed" and overlap > 0.1
    assert span["writing"][0] >= max(span["research"][1], span["analysis"][1])
    assert "RESEARCH-" in prompt and "ANALYSIS-" in prompt


def test_follow_up_history_reaches_the_agents(app_with, case):
    c = case("AGT-09", "Agent orchestration", "follow-up question", "earlier turns are given to router and writer",
             "history with a marker word")
    provider = AgentProvider(router=routing())
    history = [{"role": "user", "content": "Tell me about MARKERTOPIC."}, {"role": "assistant", "content": "It is a thing."}]
    s = run(app_with(provider), "And its limits?", history=history)
    seen = {r: "MARKERTOPIC" in p for r, p in provider.calls}
    c.actual(seen)
    assert s["status"] == "completed" and seen["router"] and seen["writing"]


@pytest.mark.parametrize("cid, label, query, code", [
    ("AGT-10", "empty query", "", "validation_error"),
    ("AGT-11", "query over 8000 characters", "x" * 8001, None),
])
def test_invalid_input(app_with, case, cid, label, query, code):
    c = case(cid, "Agent orchestration", label, "rejected before any model call", "POST /api/executions")
    provider = AgentProvider()
    client = app_with(provider)
    r = start(client, query)
    final = wait(client, r.json()["execution_id"]) if r.status_code == 202 else None
    error = r.json().get("error") if final is None else final["error"]
    c.actual({"http": r.status_code, "error": error["code"], "model_calls": len(provider.calls)})
    assert (final is None or final["status"] == "failed") and not provider.calls
    assert code is None or error["code"] == code


def test_whitespace_only_query(app_with, case):
    c = case("AGT-12", "Agent orchestration", "whitespace-only query", "rejected before any model call", "query='     '")
    provider = AgentProvider()
    client = app_with(provider)
    r = start(client, "     ")
    final = wait(client, r.json()["execution_id"]) if r.status_code == 202 else None
    c.actual({"http": r.status_code, "status": final and final["status"], "model_calls": provider.roles(),
              "error": final and final["error"]})
    assert not provider.calls


# ---- failures, retries, revisions ----

@pytest.mark.parametrize("cid, label, error", [
    ("AGT-13", "provider timeout in analysis", ProviderError(504, "provider_timeout", "slow")),
    ("AGT-14", "rate limit in analysis", ProviderError(429, "rate_limited", "later")),
    ("AGT-15", "non-retryable agent failure", ProviderError(502, "provider_bad_request", "no")),
])
def test_optional_agent_failure_is_reported_and_bounded(app_with, case, cid, label, error):
    c = case(cid, "Agent orchestration", label + " (research also selected, so analysis is optional)",
             "bounded attempts; run completes marked degraded and names the failed agent", "scripted error from analysis")
    provider = AgentProvider(router=routing(**ALL), analysis=error)
    client = app_with(provider)
    s = run(client)
    result = s["result"] or {}
    node = next(n for n in s["nodes"] if n["id"] == "agent_analysis")
    c.actual({"status": s["status"], "degraded": result.get("degraded"), "failed_agents": result.get("failed_agents"),
              "analysis_calls": provider.roles().count("analysis"), "node": node["status"],
              **check_log(events_of(client, s), s)})
    assert s["status"] == "completed" and result["degraded"] and node["status"] == "failed"
    assert provider.roles().count("analysis") <= 2


def test_required_agent_failure_fails_the_run(app_with, case):
    c = case("AGT-25", "Agent orchestration", "analysis fails when it is the only upstream of writing",
             "run fails with the agent's error; writing is skipped, nothing is made up", "analysis raises provider_bad_request")
    provider = AgentProvider(router=routing(analysis=True), analysis=ProviderError(502, "provider_bad_request", "no"))
    client = app_with(provider)
    s = run(client)
    states = {n["id"]: n["status"] for n in s["nodes"]}
    c.actual({"status": s["status"], "error": s["error"]["code"], "writing": states["agent_writing"],
              **check_log(events_of(client, s), s)})
    assert s["status"] == "failed" and states["agent_writing"] == "skipped" and "writing" not in provider.roles()


def test_writer_failure_fails_the_run_honestly(app_with, case):
    c = case("AGT-16", "Agent orchestration", "mandatory agent (writing) fails",
             "run failed with the provider's code; no answer; quality skipped", "writing raises provider_bad_request")
    provider = AgentProvider(router=routing(), writing=ProviderError(502, "provider_bad_request", "no"))
    client = app_with(provider)
    s = run(client)
    c.actual({"status": s["status"], "error": (s["error"] or {}).get("code"), "has_result": bool(s["result"]),
              "roles": provider.roles(), **check_log(events_of(client, s), s)})
    assert s["status"] == "failed" and not s["result"] and "quality" not in provider.roles()


def test_search_failure(app_with, case):
    c = case("AGT-17", "Agent orchestration", "web search fails", "failure surfaced (failed or degraded), never silent",
             "search raises ResearchError")
    provider = AgentProvider(router=routing(search=True), writing="Answer")
    s = run(app_with(provider, FakeSearch(error=ResearchError(502, "search_error", "down"))))
    result = s["result"] or {}
    c.actual({"status": s["status"], "degraded": result.get("degraded"), "failed_agents": result.get("failed_agents"),
              "error": (s["error"] or {}).get("code")})
    assert s["status"] == "failed" or (result.get("degraded") and "search" in json.dumps(result.get("failed_agents")))


def test_hung_agent_is_timed_out(app_with, case):
    c = case("AGT-18", "Agent orchestration", "agent that never returns", "agent timeout ends it; run does not hang",
             "agent_timeout_seconds=0.2, analysis blocked on a gate")
    gate = threading.Event()
    provider = AgentProvider(router=routing(**ALL), analysis=("wait", gate, "late"))
    client = app_with(provider, agent_timeout_seconds=0.2)
    began = time.monotonic()
    s = run(client)
    node = next(n for n in s["nodes"] if n["id"] == "agent_analysis")
    c.actual({"status": s["status"], "analysis": node["status"], "error": node["error"], "seconds": round(time.monotonic() - began, 2)})
    gate.set()
    assert node["status"] == "failed" and s["status"] == "completed" and s["result"]["degraded"]


@pytest.mark.parametrize("cid, label, script, revisions, status", [
    ("AGT-19", "quality rejects once, revision approved", [verdict(False), verdict(True)], 1, "approved"),
    ("AGT-20", "quality always rejects", [verdict(False)], 1, None),
])
def test_quality_revision_is_bounded(app_with, case, cid, label, script, revisions, status):
    c = case(cid, "Quality agent", label, f"at most {revisions} revision; unresolved rejection is disclosed",
             "scripted verdicts, agent_max_revisions=1")
    provider = AgentProvider(router=routing(), writing="Answer", quality=script)
    client = app_with(provider)
    s = run(client)
    q = s["result"]["quality"]
    c.actual({"quality": q["status"], "approved": q["approved"], "revisions": q["revisions"],
              "writing_calls": provider.roles().count("writing"), **check_log(events_of(client, s), s)})
    assert q["revisions"] == revisions and provider.roles().count("writing") == 2
    assert q["approved"] is (status == "approved")


def test_invented_citation_is_not_approved(app_with, case):
    c = case("AGT-21", "Citations", "draft cites a source that does not exist",
             "invalid reference removed or draft not approved", "writing cites [9] with 2 sources, quality says approved")
    provider = AgentProvider(router=routing(search=True), writing="Claim [9] and claim [1].")
    s = run(app_with(provider))
    r = s["result"]
    c.actual({"response": r["response"], "quality": r["quality"]["status"], "citations": r["citations"]})
    assert "[9]" not in r["response"] or not r["quality"]["approved"]


# ---- cancellation and concurrency ----

def test_cancellation_stops_the_agents(app_with, case):
    c = case("AGT-22", "Cancellation", "user cancels while analysis is running",
             "run and unfinished nodes cancelled; no later model calls", "gate analysis, POST /cancel")
    gate = threading.Event()
    provider = AgentProvider(router=routing(analysis=True), analysis=("wait", gate, "late"))
    client = app_with(provider)
    eid = start(client).json()["execution_id"]
    assert provider.entered["analysis"].wait(5)
    client.post(f"/api/executions/{eid}/cancel")
    s = wait(client, eid)
    gate.set()
    time.sleep(0.1)
    c.actual({"status": s["status"], "calls": provider.roles(), **check_log(events_of(client, s), s)})
    assert s["status"] == "cancelled" and provider.roles() == ["router", "analysis"]


def test_concurrent_executions_do_not_mix(app_with, case):
    c = case("AGT-23", "Concurrency", "12 simultaneous executions", "all complete; each log and answer is its own",
             "12 POSTs with distinct markers")
    provider = AgentProvider(router=routing(), writing="Answer")
    client = app_with(provider)
    ids = [start(client, f"Question MARK{i:02d}").json()["execution_id"] for i in range(12)]
    snaps = [wait(client, i) for i in ids]
    for i, s in enumerate(snaps):
        events = events_of(client, s)
        check_log(events, s)
        assert {e["execution_id"] for e in events} == {s["execution_id"]} and s["query"] == f"Question MARK{i:02d}"
        assert s["usage"]["total_tokens"] == 45  # router + writing + quality, 15 each
    c.actual({"completed": sum(s["status"] == "completed" for s in snaps), "unique_ids": len(set(ids))})
    assert len(set(ids)) == 12 and all(s["status"] == "completed" for s in snaps)


def test_active_execution_limit(app_with, case):
    c = case("AGT-24", "Concurrency", "more runs than execution_max_active", "extra start refused with a clear error",
             "execution_max_active=2 with two gated runs")
    gate = threading.Event()
    client = app_with(AgentProvider(router=("wait", gate, routing())), execution_max_active=2)
    codes = [start(client) for _ in range(3)]
    c.actual([(r.status_code, (r.json().get("error") or {}).get("code")) for r in codes])
    gate.set()
    assert [r.status_code for r in codes][:2] == [202, 202] and codes[2].status_code == 429


# ---- Phase 4: delivery, reconnect, recovery ----

def drain(ws):
    out = []
    while True:
        message = ws.receive_json()
        if message["type"] == "event":
            out.append(message["event"])
            if message["event"]["event_type"] in TERMINAL_EVENTS:
                return out


def test_websocket_delivers_every_event(app_with, case):
    c = case("TRC-01", "Execution tracing", "live WebSocket delivery", "snapshot + later events equal the server log",
             "gate the router, connect, release")
    gate = threading.Event()
    client = app_with(AgentProvider(router=("wait", gate, routing(**ALL))))
    eid = start(client).json()["execution_id"]
    with client.websocket_connect(f"/api/executions/{eid}/ws") as ws:
        first = ws.receive_json()["snapshot"]
        gate.set()
        got = drain(ws)
    s = wait(client, eid)
    log = events_of(client, s)
    c.actual({"snapshot_seq": first["last_seq"], "received": len(got), "logged": len(log)})
    assert [e["event_id"] for e in got] == [e["event_id"] for e in log[first["last_seq"]:]]


def test_disconnect_and_reconnect_recovers(app_with, case):
    c = case("TRC-02", "Execution tracing", "socket dropped mid-run, events missed, reconnect",
             "new snapshot covers the missed events; remaining events continue without a gap",
             "close after 1 event, let research run, reconnect")
    first_gate, second_gate = threading.Event(), threading.Event()
    provider = AgentProvider(router=("wait", first_gate, routing(**ALL)), writing=("wait", second_gate, "Answer [1]"))
    client = app_with(provider)
    eid = start(client).json()["execution_id"]
    with client.websocket_connect(f"/api/executions/{eid}/ws") as ws:
        before = ws.receive_json()["snapshot"]["last_seq"]
        first_gate.set()
        ws.receive_json()
    assert provider.entered["writing"].wait(5)
    with client.websocket_connect(f"/api/executions/{eid}/ws") as ws:
        recovered = ws.receive_json()["snapshot"]
        second_gate.set()
        rest = drain(ws)
    s = wait(client, eid)
    c.actual({"seq_at_disconnect": before + 1, "seq_in_new_snapshot": recovered["last_seq"], "then": len(rest),
              "final_seq": s["last_seq"]})
    assert recovered["last_seq"] > before + 1
    assert [e["seq"] for e in rest] == list(range(recovered["last_seq"] + 1, s["last_seq"] + 1))
    assert s["status"] == "completed"


def test_late_subscriber_and_polling(app_with, case):
    c = case("TRC-03", "Execution tracing", "connect after the run ended; polling fallback",
             "final snapshot sent then close 1000; GET snapshot identical", "connect after completion")
    client = app_with(AgentProvider(router=routing()))
    s = run(client)
    with client.websocket_connect(f"/api/executions/{s['execution_id']}/ws") as ws:
        snap = ws.receive_json()["snapshot"]
    c.actual({"status": snap["status"], "same_as_poll": snap == s})
    assert snap == s


def test_slow_subscriber_is_told_to_reconnect(app_with, case):
    c = case("TRC-04", "Execution tracing", "consumer falls behind the bounded queue",
             "overflow marker, so the socket is closed 1013 rather than silently skipping events", "queue filled directly",
             kind="unit")
    from app.executions.store import OVERFLOW

    gate = threading.Event()
    client = app_with(AgentProvider(router=("wait", gate, routing())))
    eid = start(client).json()["execution_id"]
    record = client.app.state.executions.store.get(eid, None, None)
    queue = record.subscribe()
    for i in range(queue.maxsize + 5):
        record.publish(object()) if hasattr(record, "publish") else record._publish(object())
    items = [queue.get_nowait() for _ in range(queue.qsize())]
    c.actual({"queued": len(items), "last_is_overflow": items[-1] is OVERFLOW})
    gate.set()
    assert items[-1] is OVERFLOW


def test_payloads_do_not_leak_secrets(app_with, case):
    c = case("TRC-05", "Execution tracing", "blocked secret in the query",
             "run fails at the privacy gate; secret absent from snapshot, events, history and usage", "query holds a fake API key")
    secret = "AIzaSyA1234567890abcdefghijklmnopqrstuv"
    provider = AgentProvider()
    client = app_with(provider)
    s = run(client, f"my key is {secret} please check")
    dump = json.dumps([s, events_of(client, s), client.get("/api/executions").json(), client.app.state.usage.calls("")])
    c.actual({"status": s["status"], "error": s["error"]["code"], "secret_present": secret in dump, "calls": provider.roles()})
    assert s["status"] == "failed" and secret not in dump and not provider.calls
