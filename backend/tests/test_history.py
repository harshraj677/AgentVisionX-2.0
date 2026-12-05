"""Durable execution history: persistence across restarts, replayable events, isolation, paging and retention."""
from datetime import datetime, timedelta, timezone

from app.history.store import HistoryStore
from tests.conftest import OK_RESULT, FakeProvider
from tests.test_executions_api import finished


def history_client(make_client, tmp_path, **overrides):
    return make_client(FakeProvider(result=OK_RESULT), history_db_path=str(tmp_path / "history.db"), **overrides)


def run_chat(client, text="Hello there"):
    started = client.post("/api/executions", json={"workflow": "chat", "chat": {"messages": [{"role": "user", "content": text}]}})
    assert started.status_code == 202, started.text
    return finished(client, started.json()["execution_id"])


def test_execution_and_events_survive_a_restart_without_another_provider_call(make_client, tmp_path):
    with history_client(make_client, tmp_path) as client:
        done = run_chat(client)
        events = client.get(f"/api/executions/{done['execution_id']}/events").json()["events"]
    provider = FakeProvider(result=OK_RESULT)
    with make_client(provider, history_db_path=str(tmp_path / "history.db")) as restarted:
        eid = done["execution_id"]
        assert restarted.get(f"/api/executions/{eid}").json() == done
        replay = restarted.get(f"/api/executions/{eid}/events").json()
        assert replay["events"] == events
        assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
        assert events[-1]["event_type"] == "execution.completed"
        listed = restarted.get("/api/executions").json()
        assert listed["persisted"] and listed["total"] == 1 and listed["executions"][0]["execution_id"] == eid
        with restarted.websocket_connect(f"/api/executions/{eid}/ws") as ws:
            assert ws.receive_json()["snapshot"]["status"] == "completed"
        assert restarted.post(f"/api/executions/{eid}/cancel").json()["status"] == "completed"
    assert provider.calls == 0


def test_list_pages_and_filters(make_client, tmp_path):
    with history_client(make_client, tmp_path) as client:
        ids = [run_chat(client, f"question {i}")["execution_id"] for i in range(3)]
        page = client.get("/api/executions", params={"limit": 2}).json()
        assert [e["execution_id"] for e in page["executions"]] == ids[::-1][:2] and page["total"] == 3
        rest = client.get("/api/executions", params={"limit": 2, "offset": 2}).json()
        assert [e["execution_id"] for e in rest["executions"]] == [ids[0]]
        assert client.get("/api/executions", params={"workflow": "agents"}).json()["total"] == 0
        assert client.get("/api/executions", params={"status": "completed"}).json()["total"] == 3
        assert client.get("/api/executions", params={"since": "2999-01-01T00:00:00Z"}).json()["total"] == 0
        assert client.get("/api/executions", params={"limit": 0}).status_code == 422


def test_text_rejected_by_the_privacy_gate_is_never_written(make_client, tmp_path):
    secret = "4111 1111 1111 1111"
    with history_client(make_client, tmp_path) as client:
        done = run_chat(client, f"My card is {secret}")
        assert done["status"] == "failed" and done["query"] is None
    assert secret.encode() not in (tmp_path / "history.db").read_bytes()


def test_history_can_be_switched_off(make_client, tmp_path):
    with history_client(make_client, tmp_path, history_enabled=False) as client:
        run_chat(client)
        listed = client.get("/api/executions").json()
        assert not listed["persisted"] and listed["total"] == 1
    assert not (tmp_path / "history.db").exists()


def test_owner_isolation_retention_and_interrupted_runs(make_client):
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    store = HistoryStore(":memory:", retention_days=30, now=lambda: now[0])
    from app.executions.store import ExecutionStore

    live = ExecutionStore(3600, 10, 10, history=store)
    record = live.create("chat", "alice")
    record.recorder.start()
    eid = record.recorder.execution_id
    assert store.get(eid, "alice").status == "running"
    assert store.get(eid, "bob") is None and store.get(eid, None) is None
    assert store.events(eid, "bob") == [] and store.list("bob")[1] == 0

    now[0] += timedelta(minutes=20)  # silent far longer than any execution may run
    cut = store.get(eid, "alice")
    assert cut.status == "failed" and cut.error.code == "server_interrupted"

    now[0] += timedelta(days=31)
    live.create("chat", "alice")  # starting a run applies retention
    assert store.get(eid, "alice") is None and store.events(eid, "alice") == []


def test_an_unwritable_history_never_breaks_a_request(make_client, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with make_client(FakeProvider(result=OK_RESULT), history_db_path=str(blocker / "history.db")) as client:
        assert run_chat(client)["status"] == "completed"
        assert client.get("/api/executions").json()["persisted"] is False


def test_another_device_cannot_read_runs_it_did_not_start_in_development_mode(make_client, tmp_path):
    from fastapi.testclient import TestClient

    with history_client(make_client, tmp_path) as mine:
        eid = run_chat(mine)["execution_id"]
        stranger = TestClient(mine.app, client=("192.168.1.50", 5000), raise_server_exceptions=False)
        assert stranger.get("/api/executions").json()["executions"] == []
        for suffix in ("", "/events", "/logs", "/graph", "/plan", "/agents"):
            assert stranger.get(f"/api/executions/{eid}{suffix}").status_code == 404, suffix
        assert stranger.post(f"/api/executions/{eid}/cancel").status_code == 404
        with stranger.websocket_connect(f"/api/executions/{eid}/ws") as ws:
            assert ws.receive_json()["code"] == "execution_not_found"
        loopback = TestClient(mine.app, client=("::ffff:127.0.0.1", 5000))
        assert loopback.get(f"/api/executions/{eid}").status_code == 200


def test_another_device_keeps_its_own_runs_and_sharing_is_opt_in(make_client, tmp_path):
    from fastapi.testclient import TestClient

    with history_client(make_client, tmp_path) as client:
        mine = run_chat(client)["execution_id"]
        phone = TestClient(client.app, client=("192.168.1.60", 5000))
        theirs = run_chat(phone)["execution_id"]
        assert [e["execution_id"] for e in phone.get("/api/executions").json()["executions"]] == [theirs]
        assert client.get("/api/executions").json()["total"] == 2
        client.app.state.settings.dev_lan_shared_history = True
        assert phone.get(f"/api/executions/{mine}").status_code == 200


def test_listing_history_does_not_use_the_budget_for_starting_runs():
    from app.core.hardening import is_expensive

    assert is_expensive("/api/executions", "POST") and not is_expensive("/api/executions", "GET")
    runs = "/api/evaluations/datasets/ds_x/runs"
    assert is_expensive(runs, "POST") and not is_expensive(runs, "GET")
