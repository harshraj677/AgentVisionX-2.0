"""F-05 in a real browser: start a run on a stand-in server, force-kill the server mid-run, start it again, and open the
run. Needs the built web app on :3000 and nothing on :8000. Starts and stops only its own server processes.
Usage: python browser_crash.py <backend venv python> <empty data folder> <evidence folder>"""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

PYTHON, DATA, OUT = sys.argv[1], sys.argv[2], Path(sys.argv[3])
SERVE = Path(__file__).resolve().parents[2] / "comprehensive-validation" / "harness" / "serve_fake.py"
WEB, API = "http://localhost:3000", "http://localhost:8000"


def call(path, body=None):
    request = urllib.request.Request(API + path, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(request, timeout=10))


def start():
    process = subprocess.Popen([PYTHON, str(SERVE), DATA, "--port", "8000", "--delay-ms", "5000"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(300):
        try:
            call("/health")
            return process
        except OSError:
            time.sleep(0.2)
    raise RuntimeError("server did not start")


def kill(process):
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    process.wait(timeout=20)


record = {"id": "WEB-20", "feature": "Web: Crashed runs", "scenario": "server force-killed during a run, then restarted",
          "preconditions": "Built web app, Edge, stand-in model, history on disk", "steps": "remediation/harness/browser_crash.py",
          "expected": "the run reads failed (server stopped) at once; its replay ends; nothing stays running",
          "kind": "browser", "bug": "F-05", "evidence": "evidence/screenshots/crashed_run.png", "date": time.strftime("%Y-%m-%d")}
server = start()
try:
    eid = call("/api/executions", {"workflow": "agents", "agents": {"query": "Compare TCP and UDP."}})["execution_id"]
    time.sleep(2)
    before = call(f"/api/executions/{eid}")["status"]
    kill(server)
    server = start()
    after = call(f"/api/executions/{eid}")
    events = call(f"/api/executions/{eid}/events")["events"]
    running = call("/api/executions?status=running")["total"]
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(f"{WEB}/executions/{eid}")
        expect(page.get_by_text("The server stopped before this execution finished").first).to_be_visible(timeout=15_000)
        (OUT / "screenshots").mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(OUT / "screenshots" / "crashed_run.png"), full_page=True)
        page.goto(f"{WEB}/replay/{eid}")
        page.wait_for_timeout(3000)
        replay_text = page.locator("main").inner_text()
        page.screenshot(path=str(OUT / "screenshots" / "crashed_replay.png"), full_page=True)
        browser.close()
    seqs = [e["seq"] for e in events]
    assert before == "running" and after["status"] == "failed" and after["error"]["code"] == "server_interrupted"
    assert seqs == list(range(1, len(seqs) + 1)) and events[-1]["event_type"] == "execution.failed" and running == 0
    assert "incomplete" not in replay_text.lower(), replay_text[:300]
    record.update(status="PASS", failure="", actual=f"{eid}: running before the kill; after restart failed/server_interrupted, "
                  f"{len(events)} contiguous events ending execution.failed, 0 runs listed as running")
except Exception as exc:
    record.update(status="FAIL", failure=f"{type(exc).__name__}: {exc}"[:600], actual="did not meet the expectation")
finally:
    kill(server)
path = OUT / "audit_cases.json"
cases = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
cases["WEB-20"] = record
path.write_text(json.dumps(dict(sorted(cases.items())), indent=1), encoding="utf-8")
print(record["status"], record["actual"], record["failure"])
