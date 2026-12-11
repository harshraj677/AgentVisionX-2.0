"""Phase 10, API side: Playground, Evaluations, history/replay, activity. Scripted model, real storage code (temp files)."""
import json
import time

import pytest

from tests.agent_fakes import AgentProvider, routing
from tests.research_fakes import FakeSearch


@pytest.fixture
def server(make_client, tmp_path):
    opened = []

    def build(provider=None, **settings):
        client = make_client(provider or AgentProvider(router=routing(), writing="Answer"),
                             history_db_path=str(tmp_path / "history.db"), usage_db_path=str(tmp_path / "usage.db"),
                             **settings)
        client.app.state.orchestrator.search = FakeSearch()
        client.__enter__()
        opened.append(client)
        return client

    yield build
    for c in opened:
        c.__exit__(None, None, None)


def finish(client, eid):
    for _ in range(1000):
        s = client.get(f"/api/executions/{eid}").json()
        if s["status"] in ("completed", "failed", "cancelled"):
            return s
        time.sleep(0.01)
    raise AssertionError("timeout")


def start(client, query="Explain TLS.", **extra):
    return finish(client, client.post("/api/executions", json={"workflow": "agents", "agents": {"query": query, **extra}}).json()["execution_id"])


def test_playground_create_edit_run_compare(server, case):
    c = case("PLY-01", "Prompt Playground", "create, add version, run both, compare runs",
             "two versions; each run listed with its version, tokens, models, agents, response", "API calls")
    client = server()
    prompt = client.post("/api/prompts", json={"name": "tls", "text": "Explain TLS.", "config": {}}).json()
    prompt = client.post(f"/api/prompts/{prompt['id']}/versions",
                         json={"text": "Explain TLS briefly.", "config": {"agents": ["writing"]}}).json()
    for v in prompt["versions"]:
        start(client, v["text"], origin="playground", prompt_version_id=v["id"], **{k: x for k, x in v["config"].items() if x is not None})
    runs = client.get(f"/api/prompts/{prompt['id']}/runs").json()["runs"]
    listed = client.get("/api/executions").json()["executions"]
    c.actual({"versions": len(prompt["versions"]), "runs": [(r["version"], r["status"], r["usage"]["total_tokens"], r["agents"]) for r in runs],
              "sources": sorted({e["source"] for e in listed})})
    assert sorted(r["version"] for r in runs) == [1, 2] and all(r["response"] == "Answer" for r in runs)
    assert {e["source"] for e in listed} == {"playground"}


@pytest.mark.parametrize("cid, label, body, status", [
    ("PLY-02", "invalid saved model option", {"name": "x", "text": "hi", "config": {"routing_policy": "fastest"}}, 422),
    ("PLY-03", "unknown option field", {"name": "x", "text": "hi", "config": {"temperature": 1}}, 422),
    ("PLY-04", "secret in prompt text", {"name": "x", "text": "key AIzaSyA1234567890abcdefghijklmnopqrstuv"}, None),
])
def test_playground_errors(server, case, cid, label, body, status):
    c = case(cid, "Prompt Playground", label, "refused; nothing stored", "POST /api/prompts")
    client = server()
    r = client.post("/api/prompts", json=body)
    stored = client.get("/api/prompts").json()["prompts"]
    c.actual({"http": r.status_code, "code": (r.json().get("error") or {}).get("code"), "stored": len(stored)})
    assert r.status_code >= 400 and not stored and (status is None or r.status_code == status)


def test_evaluation_dataset_run(server, case):
    c = case("EVL-01", "Evaluations", "create a dataset, run it with the judge", "run completes; each case scored",
             "2 cases, scripted judge")
    client = server()
    made = client.post("/api/evaluations/datasets", json={"name": "d", "cases": [{"question": "What is TLS?"}, {"question": "What is DNS?"}]})
    dataset = made.json()
    run = client.post(f"/api/evaluations/datasets/{dataset['id']}/runs", json={"label": "audit", "model_assisted": True}).json()
    for _ in range(600):
        got = client.get(f"/api/evaluations/runs/{run['id']}").json()
        if got["status"] != "running":
            break
        time.sleep(0.02)
    c.actual({"dataset_http": made.status_code, "run": got["status"], "results": got["results"]})
    assert made.status_code == 201 and got["status"] == "completed" and len(got["results"]) == 2


def test_history_survives_restart_and_replays(server, case):
    c = case("HIS-01", "History and replay", "restart the app on the same history file",
             "run listed; snapshot, events and metrics identical to before the restart", "two app instances")
    first = server()
    s = start(first)
    eid = s["execution_id"]
    events = first.get(f"/api/executions/{eid}/events").json()
    metrics = first.get(f"/api/executions/{eid}/metrics").json()["totals"]
    second = server()
    after = second.get(f"/api/executions/{eid}").json()
    same_events = second.get(f"/api/executions/{eid}/events").json()["events"] == events["events"]
    listed = [e["execution_id"] for e in second.get("/api/executions").json()["executions"]]
    with second.websocket_connect(f"/api/executions/{eid}/ws") as ws:
        ws_snapshot = ws.receive_json()
    c.actual({"listed": eid in listed, "snapshot_equal": after == s, "events_equal": same_events, "events": events["last_seq"],
              "metrics_equal": second.get(f"/api/executions/{eid}/metrics").json()["totals"] == metrics,
              "websocket_after_restart": ws_snapshot.get("type") + ":" + str(ws_snapshot.get("code"))})
    assert eid in listed and after == s and same_events


def test_export_matches_server_state(server, case):
    c = case("HIS-02", "Export", "the JSON export is the snapshot object the page holds",
             "snapshot from WebSocket recovery equals the REST snapshot (export is a client-side dump of it)",
             "compare after completion")
    client = server()
    s = start(client)
    with client.websocket_connect(f"/api/executions/{s['execution_id']}/ws") as ws:
        via_ws = ws.receive_json()["snapshot"]
    c.actual({"equal": via_ws == s, "bytes": len(json.dumps(s))})
    assert via_ws == s


def test_activity_analytics_agents_endpoints(server, case):
    c = case("API-01", "Activity, agents, analytics, usage, settings", "read endpoints after two runs",
             "all 200 with figures that include the runs", "GET each")
    client = server()
    start(client)
    start(client)
    paths = ["/api/agents", "/api/usage/summary", "/api/usage/agents", "/api/usage/history", "/api/usage/executions",
             "/api/performance/agents", "/api/cost", "/api/providers", "/api/executions", "/health", "/api/ready"]
    got = {p: client.get(p).status_code for p in paths}
    got = {k: v for k, v in got.items()}
    usage = client.get("/api/usage/summary").json()
    c.actual({"status": got, "usage_summary_keys": sorted(usage)[:12]})
    assert set(got.values()) == {200}
