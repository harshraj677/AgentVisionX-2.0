"""Audit scenario harness. Real application code; model, search, embeddings and identity provider are test doubles unless a
file says otherwise. Each test declares a case; the outcome pytest observes is written to evidence/audit_cases.json."""
import json
import os
import sys
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[3] / "backend"
OUT = Path(os.environ.get("AUDIT_EVIDENCE") or Path(__file__).resolve().parents[1] / "evidence")
sys.path.insert(0, str(BACKEND))
os.environ["USAGE_DB_PATH"] = ":memory:"
os.environ["HISTORY_DB_PATH"] = ":memory:"

from tests.conftest import _tests_never_open_a_connection_to_a_non_test_database, make_client  # noqa: E402,F401

CASES: dict[str, dict] = {}


class Case(dict):
    def actual(self, value) -> None:
        self["actual"] = value if isinstance(value, str) else json.dumps(value, default=str)


@pytest.fixture
def case(request):
    def start(cid, feature, scenario, expected, steps, preconditions="Test app, scripted model", kind="mocked", bug=""):
        record = Case(id=cid, feature=feature, scenario=scenario, preconditions=preconditions, steps=steps,
                      expected=expected, actual="", kind=kind, bug=bug,
                      evidence=f"harness/{Path(request.node.fspath).name}::{request.node.name}")
        request.node._audit_case = record
        return record

    return start


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    record = getattr(item, "_audit_case", None)
    if record is None or report.when != "call":
        return
    record["status"] = "PASS" if report.passed else "SKIPPED" if report.skipped else "FAIL"
    record["date"] = time.strftime("%Y-%m-%d")
    record["failure"] = "" if report.passed else str(report.longrepr)[-600:]
    CASES[record["id"]] = dict(record)


def pytest_sessionfinish(session):
    path = OUT / "audit_cases.json"
    merged = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    merged.update(CASES)
    path.write_text(json.dumps(dict(sorted(merged.items())), indent=1), encoding="utf-8")
