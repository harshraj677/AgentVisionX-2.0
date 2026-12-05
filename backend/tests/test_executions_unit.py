"""Execution graph: data model, lifecycle, events and store. Pure unit tests (no server, provider or network)."""
import pytest

from app.core.errors import AppError
from app.executions.store import MAX_SUBSCRIBERS_PER_EXECUTION, OVERFLOW, SUBSCRIBER_QUEUE_SIZE, ExecutionStore
from app.executions.trace import MAX_TEXT_CHARS, ExecutionRecorder, InvalidTransition
from app.executions.workflows import WORKFLOWS
from app.schemas.chat import Usage
from app.schemas.execution import ExecutionError

CHAT_NODES = ["query_input", "input_privacy", "context_analysis", "response_generation", "response_check"]
RESEARCH_NODES = ["query_input", "input_privacy", "context_analysis", "retrieval", "response_generation",
                  "response_check", "citation_check"]
BOOM = ExecutionError(code="provider_error", message="provider failed", status_code=502)


def recorder(workflow="chat"):
    events = []
    return ExecutionRecorder(workflow, publish=events.append), events


def statuses(rec):
    return {n.id: n.status for n in rec.state.nodes}


def test_execution_ids_are_unique_and_unguessable():
    ids = {recorder()[0].execution_id for _ in range(500)}
    assert len(ids) == 500
    assert all(i.startswith("exec_") and len(i) == 37 for i in ids)


@pytest.mark.parametrize("workflow, expected", [("chat", CHAT_NODES), ("research", RESEARCH_NODES)])
def test_initial_graph_has_every_node_pending_and_sequential_edges(workflow, expected):
    rec, events = recorder(workflow)
    s = rec.snapshot()
    assert [n.id for n in s.nodes] == expected
    assert [(e.source, e.target) for e in s.edges] == list(zip(expected, expected[1:]))
    assert len({e.id for e in s.edges}) == len(s.edges)
    assert all(n.status == "pending" and n.execution_id == s.execution_id for n in s.nodes)
    assert all(n.input is None and n.output is None and n.started_at is None and n.duration_ms is None for n in s.nodes)
    assert all(e.status == "pending" for e in s.edges)
    assert (s.status, s.current_node_id, s.error, s.query, s.started_at) == ("pending", None, None, None, None)
    assert events == []  # creating a graph is not execution activity


def test_chat_has_no_fake_retrieval_or_reasoning_node_and_says_why():
    names = {n.name for n in WORKFLOWS["chat"].nodes}
    assert not names & {"Retrieval", "Reasoning", "Quality Check"}
    unavailable = {u.name: u.reason for u in recorder()[0].snapshot().unavailable_stages}
    assert set(unavailable) == {"Retrieval", "Reasoning"} and all(unavailable.values())


def test_a_node_goes_running_then_completed_with_timestamps_duration_and_data(monkeypatch):
    clock = iter([100.0, 200.0, 200.25])
    monkeypatch.setattr("app.executions.trace.time.perf_counter", lambda: next(clock))
    rec, _ = recorder()
    rec.start()
    with rec.stage("query_input", {"message_count": 1}) as run:
        node = rec.node("query_input")
        assert node.status == "running" and rec.state.current_node_id == "query_input"
        assert node.started_at and node.completed_at is None and node.duration_ms is None
        run.output = {"valid": True}
    node = rec.node("query_input")
    assert (node.status, node.input, node.output) == ("completed", {"message_count": 1}, {"valid": True})
    assert node.completed_at >= node.started_at
    assert node.duration_ms == 250.0
    assert rec.state.current_node_id is None
    assert statuses(rec)["input_privacy"] == "pending"  # nothing else moved on its own


def test_edges_follow_the_status_of_the_node_they_lead_to():
    rec, _ = recorder()
    rec.start()
    with rec.stage("query_input"):
        pass
    with rec.stage("input_privacy"):
        assert rec.state.edges[0].status == "active"
    assert [e.status for e in rec.state.edges] == ["completed", "pending", "pending", "pending"]


def test_a_failing_stage_fails_that_node_keeps_completed_ones_and_skips_the_rest():
    rec, events = recorder()
    rec.start()
    with rec.stage("query_input"):
        pass
    with pytest.raises(AppError):
        with rec.stage("input_privacy"):
            raise AppError(403, "privacy_blocked", "Blocked by policy.")
    rec.fail(ExecutionError(code="privacy_blocked", message="Blocked by policy.", status_code=403))
    assert statuses(rec) == {
        "query_input": "completed", "input_privacy": "failed", "context_analysis": "skipped",
        "response_generation": "skipped", "response_check": "skipped",
    }
    failed = rec.node("input_privacy")
    assert (failed.error.code, failed.error.message) == ("privacy_blocked", "Blocked by policy.")
    assert failed.duration_ms is not None and failed.output is None
    skipped = rec.node("response_generation")
    assert (skipped.started_at, skipped.completed_at, skipped.duration_ms, skipped.input, skipped.output) == (None,) * 5
    assert rec.state.status == "failed" and rec.state.error.code == "privacy_blocked" and rec.state.result is None
    assert [e.status for e in rec.state.edges] == ["completed", "skipped", "skipped", "skipped"]
    types = [e.event_type for e in events if e.event_type != "node.log"]
    assert types == ["execution.started", "node.started", "node.completed", "node.started", "node.failed",
                     "node.skipped", "node.skipped", "node.skipped", "execution.failed"]


def test_unexpected_exception_text_is_never_stored():
    rec, events = recorder()
    rec.start()
    with pytest.raises(ValueError):
        with rec.stage("query_input"):
            raise ValueError("secret sk-live-123 in /srv/internal/path")
    rec.fail(ExecutionError(code="internal_error", message="An unexpected server error occurred.", status_code=500))
    dump = rec.snapshot().model_dump_json() + "".join(e.model_dump_json() for e in events)
    assert "sk-live-123" not in dump and "/srv/internal" not in dump
    assert rec.node("query_input").error.code == "internal_error"


def test_failing_while_a_node_is_running_marks_it_failed_with_that_reason():
    rec, _ = recorder()
    rec.start()
    rec.start_node("query_input")
    rec.fail(ExecutionError(code="execution_timeout", message="Too long.", status_code=504))
    assert statuses(rec)["query_input"] == "failed" and rec.node("query_input").error.code == "execution_timeout"
    assert set(statuses(rec).values()) == {"failed", "skipped"}
    assert rec.state.current_node_id is None


def test_success_is_impossible_unless_every_node_really_completed():
    rec, _ = recorder()
    rec.start()
    with rec.stage("query_input"):
        pass
    with pytest.raises(InvalidTransition, match="unfinished"):
        rec.complete({"ok": True})
    assert rec.state.status == "running" and rec.state.result is None


def test_a_completed_execution_records_result_times_and_usage():
    rec, events = recorder()
    rec.start()
    usage = Usage(input_tokens=1, output_tokens=2, total_tokens=3, source="provider")
    for node_id in CHAT_NODES:
        with rec.stage(node_id) as run:
            if node_id == "response_generation":
                run.usage = usage
    rec.complete({"message": "x"})
    s = rec.snapshot()
    assert (s.status, s.result, s.current_node_id, s.error) == ("completed", {"message": "x"}, None, None)
    assert s.created_at <= s.started_at <= s.completed_at and s.duration_ms >= 0
    assert s.usage == usage and rec.node("response_generation").usage == usage
    assert all(n.usage is None for n in s.nodes if n.id != "response_generation")
    assert events[-1].event_type == "execution.completed" and events[-1].data["execution"]["result"] == {"message": "x"}


def test_usage_the_provider_did_not_report_is_not_attached():
    rec, _ = recorder()
    rec.start()
    with rec.stage("query_input") as run:
        run.usage = Usage()  # source="unavailable"
    assert rec.node("query_input").usage is None and rec.state.usage is None


@pytest.mark.parametrize("bad", [
    lambda r: r.start(),
    lambda r: r.start_node("input_privacy"),  # query_input is still running
    lambda r: r.start_node("reasoning"),
    lambda r: r.complete_node("input_privacy"),
])
def test_impossible_transitions_are_rejected(bad):
    rec, _ = recorder()
    rec.start()
    rec.start_node("query_input")
    with pytest.raises(InvalidTransition):
        bad(rec)


def test_events_are_numbered_without_gaps_unique_and_match_the_snapshot():
    rec, events = recorder()
    rec.start()
    with rec.stage("query_input"):
        rec.log("INFO", "inside", "query_input")
    rec.fail(BOOM)
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    assert rec.snapshot().last_seq == len(events)
    assert len({e.event_id for e in events}) == len(events)
    assert all(e.execution_id == rec.execution_id and e.timestamp.endswith("Z") for e in events)
    started = next(e for e in events if e.event_type == "node.started")
    assert (started.node_id, started.status, started.data["name"]) == ("query_input", "running", "Query Input")


def test_a_terminal_execution_emits_nothing_more():
    rec, events = recorder()
    rec.start()
    rec.fail(BOOM)
    count = len(events)
    rec.fail(BOOM)
    assert len(events) == count


def test_logs_carry_timestamp_execution_node_and_severity():
    rec, _ = recorder()
    rec.start()
    with pytest.raises(AppError):
        with rec.stage("query_input"):
            raise AppError(422, "empty_message", "The message is empty.")
    rec.fail(ExecutionError(code="empty_message", message="The message is empty.", status_code=422))
    logs = rec.snapshot().logs
    assert [log.id for log in logs] == list(range(1, len(logs) + 1))
    assert all(log.execution_id == rec.execution_id and log.timestamp for log in logs)
    assert (logs[0].message, logs[0].node_id, logs[0].level) == ("Execution started", None, "INFO")
    assert any(log.level == "ERROR" and log.node_id == "query_input" and "empty_message" in log.message for log in logs)
    assert {log.level for log in logs} == {"INFO", "WARNING", "ERROR"}


def test_the_query_is_hidden_until_approved_and_long_text_is_clipped():
    rec, _ = recorder()
    assert rec.snapshot().query is None
    rec.approve_query("x" * (MAX_TEXT_CHARS + 50))
    assert len(rec.snapshot().query) < MAX_TEXT_CHARS + 50 and "truncated" in rec.snapshot().query


def test_snapshots_are_copies():
    rec, _ = recorder()
    s = rec.snapshot()
    s.nodes[0].status = "completed"
    assert rec.node("query_input").status == "pending"


# ---- store -----------------------------------------------------------------------------------------------------------

def test_unknown_and_foreign_ids_look_identical():
    store = ExecutionStore(ttl_seconds=60, max_stored=10, max_active=10)
    record = store.create("chat", owner="alice")
    assert store.get(record.recorder.execution_id, "alice") is record
    errors = []
    for execution_id, owner in [("exec_nope", "alice"), (record.recorder.execution_id, "bob"), (record.recorder.execution_id, None)]:
        with pytest.raises(AppError) as exc:
            store.get(execution_id, owner)
        errors.append((exc.value.status_code, exc.value.code, exc.value.message))
    assert len(set(errors)) == 1 and errors[0][:2] == (404, "execution_not_found")


def test_active_executions_are_capped_and_running_ones_are_never_evicted():
    now = [0.0]
    store = ExecutionStore(ttl_seconds=60, max_stored=2, max_active=2, clock=lambda: now[0])
    a, _b = store.create("chat", None), store.create("chat", None)
    with pytest.raises(AppError) as exc:
        store.create("chat", None)
    assert (exc.value.status_code, exc.value.code) == (429, "too_many_executions")
    now[0] = 10_000
    assert store.get(a.recorder.execution_id, None) is a  # past the TTL, but still running


def test_finished_executions_expire_and_the_oldest_go_first_when_full():
    now = [0.0]
    store = ExecutionStore(ttl_seconds=60, max_stored=2, max_active=5, clock=lambda: now[0])
    first, second = store.create("chat", None), store.create("chat", None)
    first.recorder.fail(BOOM)
    second.recorder.fail(BOOM)
    third = store.create("chat", None)
    assert len(store) == 2
    with pytest.raises(AppError):
        store.get(first.recorder.execution_id, None)
    now[0] = 61
    with pytest.raises(AppError):
        store.get(second.recorder.execution_id, None)
    assert store.get(third.recorder.execution_id, None) is third


def test_subscribers_receive_events_and_a_slow_one_is_dropped_with_a_marker():
    store = ExecutionStore(ttl_seconds=60, max_stored=10, max_active=10)
    record = store.create("chat", None)
    queue = record.subscribe()
    record.recorder.start()
    assert queue.get_nowait().event_type == "execution.started"
    while queue.qsize():
        queue.get_nowait()
    for i in range(SUBSCRIBER_QUEUE_SIZE + 1):
        record.recorder.log("INFO", f"line {i}")
    assert queue not in record.subscribers
    drained = [queue.get_nowait() for _ in range(queue.qsize())]
    assert drained[-1] is OVERFLOW


def test_subscribers_are_limited_per_execution():
    store = ExecutionStore(ttl_seconds=60, max_stored=10, max_active=10)
    record = store.create("chat", None)
    queues = [record.subscribe() for _ in range(MAX_SUBSCRIBERS_PER_EXECUTION)]
    with pytest.raises(AppError):
        record.subscribe()
    record.unsubscribe(queues[0])
    assert record.subscribe()
