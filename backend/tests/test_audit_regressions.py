"""Regression tests for defects found in the December 2026 end-to-end audit (reports/comprehensive-validation/).
All providers here are scripted fakes; nothing leaves the machine."""
import subprocess
import time

import pytest

from app.core.hardening import is_expensive
from app.documents import ocr
from app.providers.base import ProviderError, ProviderResult
from app.router.classifier import UNKNOWN
from app.router.router import RoutedFailure, RoutingError
from app.schemas.chat import Usage
from tests.agent_fakes import AgentProvider, routing
from tests.helpers import Clock, ScriptedProvider, make_router
from tests.test_multi_provider import err, go, pair


def run_to_end(client, query="Say hello"):
    eid = client.post("/api/executions", json={"workflow": "agents", "agents": {"query": query}}).json()["execution_id"]
    for _ in range(2000):
        snapshot = client.get(f"/api/executions/{eid}").json()
        if snapshot["status"] != "running":
            return snapshot
        time.sleep(0.005)
    raise AssertionError("execution did not finish")


# ---- BUG-001: a rejected key must not move later calls to the backup provider -----------------------------------------

@pytest.mark.parametrize("code", ["provider_auth_error", "provider_quota_exhausted"])
def test_bug001_the_next_call_is_not_silently_moved_to_a_backup(code):
    router, a, b = pair([err(code)])
    with pytest.raises(RoutedFailure):
        go(router)
    with pytest.raises(RoutingError) as e:
        go(router)  # the breaker is open: it must still say why, not quietly use the backup
    assert e.value.code == code and b.calls == []


def test_bug001_the_primary_is_tried_again_after_the_cooldown():
    clock = Clock()
    router = make_router({"gemini": ScriptedProvider("gemini", models=("flash",), script={"flash": [err("provider_auth_error")]}),
                          "deepseek": ScriptedProvider("deepseek", models=("ds",))},
                         clock=clock, router_provider_priority="gemini,deepseek", router_cooldown_seconds=60)
    with pytest.raises(RoutedFailure):
        go(router)
    clock.now += 61
    assert go(router).selected.provider == "gemini"


def test_bug001_temporary_failures_still_use_the_backup_on_the_next_call():
    router, a, b = pair([err("model_not_found")])
    go(router)
    assert go(router).selected.provider == "deepseek"


def test_bug001_explicitly_choosing_the_other_provider_still_works():
    router, a, b = pair([err("provider_auth_error")])
    with pytest.raises(RoutedFailure):
        go(router)
    assert router.plan(UNKNOWN, None, "deepseek", None, False).ordered[0].provider == "deepseek"


def test_bug001_multi_agent_run_reports_the_bad_key_and_never_reaches_the_backup(make_client):
    bad_key = ProviderError(502, "provider_auth_error", "bad key")
    primary = AgentProvider(router=bad_key, analysis=bad_key, writing=bad_key)
    backup = AgentProvider(router=routing(), writing="BACKUP ANSWER")
    backup.name = "deepseek"
    backup.is_enabled = lambda: True
    client = make_client(primary, router_provider_priority="gemini,deepseek")
    client.app.state.registry._providers["deepseek"] = backup
    with client:
        snapshot = run_to_end(client)
    assert snapshot["status"] == "failed" and snapshot["error"]["code"] == "provider_auth_error"
    assert backup.calls == []


# ---- BUG-002: Settings > Providers must price thinking tokens like the cost report ------------------------------------

class _Thinking(AgentProvider):
    async def generate(self, messages, model, system=None):
        out = await super().generate(messages, model, system)
        return ProviderResult(out.text, out.model,
                              Usage(input_tokens=1000, output_tokens=100, total_tokens=2100, source="provider"))


def test_bug002_provider_page_cost_equals_the_cost_report(make_client):
    client = make_client(_Thinking(router=routing(), writing="x"),
                         model_profiles={"test-model": {"input_cost_per_mtok": 1.0, "output_cost_per_mtok": 10.0}})
    with client:
        run_to_end(client)
        report = client.get("/api/cost").json()["totals"]
        gemini = next(p for p in client.get("/api/providers").json()["providers"] if p["name"] == "gemini")
    # 3 calls x (1000 input x $1 + 1100 billed output x $10) / 1e6
    assert report["estimated_cost"] == pytest.approx(0.036) and gemini["estimated_cost"] == pytest.approx(0.036)


# ---- BUG-003: evaluation runs could never confirm a privacy warning ---------------------------------------------------

def _evaluate(client, ack):
    dataset = client.post("/api/evaluations/datasets", json={
        "name": "d", "cases": [{"question": "Who was Albert Einstein?"}], "privacy_ack": True}).json()
    return client.post(f"/api/evaluations/datasets/{dataset['id']}/runs", json={"label": "r", "privacy_ack": ack})


def test_bug003_a_warning_is_asked_for_before_anything_runs(make_client):
    provider = AgentProvider(router=routing(), writing="A scientist.")
    client = make_client(provider)
    with client:
        response = _evaluate(client, ack=False)
    assert response.status_code == 409 and response.json()["error"]["code"] == "privacy_confirmation_required"
    assert provider.calls == []


def test_bug003_a_confirmed_warning_lets_the_case_run(make_client):
    client = make_client(AgentProvider(router=routing(), writing="A scientist."))
    with client:
        run = _evaluate(client, ack=True).json()
        for _ in range(2000):
            got = client.get(f"/api/evaluations/runs/{run['id']}").json()
            if got["status"] != "running":
                break
            time.sleep(0.005)
    assert [r["status"] for r in got["results"]] == ["completed"]
    assert "privacy_ack" not in got["config"]


# ---- BUG-004: the OCR page time limit was only checked every 200 ms ---------------------------------------------------

class _FinishesAfter100ms:
    returncode = 0

    def __init__(self, *args, **kwargs):
        self.started, self.killed = time.monotonic(), False

    def communicate(self, input=None, timeout=None):
        left = self.started + 0.1 - time.monotonic()
        if not self.killed and timeout is not None and timeout < left:
            time.sleep(timeout)
            raise subprocess.TimeoutExpired("tesseract", timeout)
        time.sleep(max(0, 0 if self.killed else left))
        return b"text", None

    def poll(self):
        return 0 if self.killed or time.monotonic() - self.started >= 0.1 else None

    def kill(self):
        self.killed = True


def test_bug004_a_limit_shorter_than_the_poll_interval_is_enforced(monkeypatch):
    engine = ocr.TesseractEngine(None, "eng", 0.001)
    engine._status = ("tesseract", None)
    monkeypatch.setattr(ocr.subprocess, "Popen", _FinishesAfter100ms)
    with pytest.raises(ocr.OcrError) as e:
        engine._run([], b"", None)
    assert e.value.code == "ocr_timeout"


def test_bug004_a_page_inside_its_limit_is_still_returned(monkeypatch):
    engine = ocr.TesseractEngine(None, "eng", 5)
    engine._status = ("tesseract", None)
    monkeypatch.setattr(ocr.subprocess, "Popen", _FinishesAfter100ms)
    assert engine._run([], b"", None) == b"text"


# ---- BUG-005: the judge prompt was privacy-checked only up to MAX_MESSAGE_CHARS ---------------------------------------

def test_bug005_personal_data_past_the_message_limit_is_not_sent_to_the_judge(make_client):
    answer = ("The weather was calm. " * 420) + " Contact the desk at synthetic.person@example.com today."
    provider = AgentProvider(router=routing(), writing=answer)
    client = make_client(provider)
    with client:
        snapshot = run_to_end(client, "Describe the weather")
        result = client.post(f"/api/evaluations/executions/{snapshot['execution_id']}", json={"model_assisted": True}).json()
    assert "judge" not in provider.roles()
    assert "privacy check" in result["judgement_error"] and result["judgement"] is None


# ---- BUG-006: scoring one execution spends a model call but used the cheap rate-limit budget --------------------------

def test_bug006_scoring_an_execution_counts_as_an_expensive_request():
    assert is_expensive("/api/evaluations/executions/exec_abc", "POST")
    assert not is_expensive("/api/evaluations/runs/er_abc", "GET")


# ---- BUG-008: recording a run's events waited for the disk twice per event, on the event loop ----

def test_history_file_records_events_without_a_disk_sync_each(tmp_path):
    from app.history.store import HistoryStore

    store = HistoryStore(str(tmp_path / "history.db"))
    db = store._connect()
    pragma = lambda name: db.execute(f"PRAGMA {name}").fetchone()[0]  # noqa: E731
    assert pragma("journal_mode") == "wal" and pragma("synchronous") == 1  # NORMAL
    with store.transaction() as saved:  # data the user asked to save is still synced to disk
        assert saved.execute("PRAGMA synchronous").fetchone()[0] == 2
        saved.execute("INSERT INTO prompts VALUES ('p','',NULL,'n','t')")
    assert pragma("synchronous") == 1
    store.close()
    reopened = HistoryStore(str(tmp_path / "history.db"))
    with reopened.transaction() as db2:
        assert db2.execute("SELECT name FROM prompts").fetchone()[0] == "n"
    reopened.close()


# ---- BUG-009: the deployed API kept history, usage and provider settings inside the replaceable container ----

def test_deployment_keeps_the_data_folder_in_a_volume():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    compose = (root / "deploy" / "docker-compose.yml").read_text(encoding="utf-8")
    api = compose.split("\n  api:\n", 1)[1].split("\n  caddy:\n", 1)[0]
    assert "- appdata:/srv/data" in api and "\n  appdata:" in compose
    assert "mkdir -p /srv/data && chown" in (root / "backend" / "Dockerfile").read_text(encoding="utf-8")
