"""Network tests against serve_fake.py: restart after a hard kill, WebSocket reconnect, and load with 1/5/10/20 concurrent
runs, history on and off. Starts and stops only its own server processes. Results: evidence/server_tests.json."""
import asyncio
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import httpx
import websockets

HERE = Path(__file__).resolve().parent
OUT = Path(os.environ.get("AUDIT_EVIDENCE") or HERE.parent / "evidence")
PORT = 8123
BASE = f"http://127.0.0.1:{PORT}"
TERMINAL = ("execution.completed", "execution.failed", "execution.cancelled")
BODY = {"workflow": "agents", "agents": {"query": "Compare TCP and UDP."}}


class Server:
    def __init__(self, data: str, *extra: str):
        self.process = subprocess.Popen([sys.executable, str(HERE / "serve_fake.py"), data, "--port", str(PORT), *extra],
                                        stdout=subprocess.DEVNULL, stderr=open(Path(data) / "server.err", "a"))
        for _ in range(200):
            try:
                httpx.get(f"{BASE}/health", timeout=1)
                return
            except httpx.HTTPError:
                time.sleep(0.2)
        raise RuntimeError("server did not start")

    def stats(self) -> dict:
        # The venv launcher starts a child interpreter, so add up the process and its children.
        script = (f"$ids=@({self.process.pid}) + @((Get-CimInstance Win32_Process -Filter 'ParentProcessId={self.process.pid}').ProcessId);"
                  "$p=Get-Process -Id $ids -ErrorAction SilentlyContinue;"
                  "'{0} {1}' -f ($p | Measure-Object CPU -Sum).Sum, ($p | Measure-Object WorkingSet64 -Sum).Sum")
        cpu, memory = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True).stdout.split()
        return {"cpu_s": float(cpu), "rss_mb": round(int(memory) / 1e6, 1)}

    def kill(self):
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.process.pid)], capture_output=True)
        self.process.wait(timeout=20)


def percentile(values, p):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(p / 100 * len(ordered) + 0.5) - 1))]


def summary(values):
    return {"median": round(statistics.median(values), 1), "mean": round(statistics.mean(values), 1),
            "p95": round(percentile(values, 95), 1), "max": round(max(values), 1)}


async def follow(ws_url):
    """Returns (snapshot_seq, received events, delivery lags in ms)."""
    async with websockets.connect(ws_url, max_size=None) as ws:
        first = json.loads(await ws.recv())["snapshot"]
        events, lags = [], []
        if first["status"] in ("completed", "failed", "cancelled"):
            return first["last_seq"], events, lags
        while True:
            message = json.loads(await ws.recv())
            if message["type"] != "event":
                continue
            event = message["event"]
            sent = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00")).timestamp()
            lags.append((time.time() - sent) * 1000)
            events.append(event)
            if event["event_type"] in TERMINAL:
                return first["last_seq"], events, lags


async def one_run(client):
    started = time.perf_counter()
    response = await client.post("/api/executions", json=BODY)
    post_ms = (time.perf_counter() - started) * 1000
    eid = response.json()["execution_id"]
    seq0, events, lags = await follow(f"ws://127.0.0.1:{PORT}/api/executions/{eid}/ws")
    total_ms = (time.perf_counter() - started) * 1000
    log = (await client.get(f"/api/executions/{eid}/events")).json()["events"]
    snapshot = (await client.get(f"/api/executions/{eid}")).json()
    complete = [e["seq"] for e in events] == list(range(seq0 + 1, len(log) + 1)) and [e["seq"] for e in log] == list(range(1, len(log) + 1))
    return {"ok": snapshot["status"] == "completed", "complete": complete, "post_ms": post_ms, "total_ms": total_ms,
            "lags": lags, "events": len(log), "server_ms": snapshot["duration_ms"]}


async def load(server, concurrency, total):
    async with httpx.AsyncClient(base_url=BASE, timeout=60) as client:
        gate = asyncio.Semaphore(concurrency)

        async def bounded():
            async with gate:
                try:
                    return await one_run(client)
                except Exception as exc:
                    return {"ok": False, "error": type(exc).__name__}

        before = server.stats()
        started = time.perf_counter()
        results = await asyncio.gather(*(bounded() for _ in range(total)))
        wall = time.perf_counter() - started
        after = server.stats()
        reads = []
        for _ in range(50):
            t = time.perf_counter()
            await client.get("/api/executions?limit=50")
            reads.append((time.perf_counter() - t) * 1000)
    good = [r for r in results if "total_ms" in r]
    return {"concurrency": concurrency, "runs": total, "succeeded": sum(r["ok"] for r in results),
            "event_complete": sum(r.get("complete", False) for r in results), "wall_s": round(wall, 2),
            "runs_per_s": round(total / wall, 2), "events_per_run": sorted({r["events"] for r in good}),
            "end_to_end_ms": summary([r["total_ms"] for r in good]),
            "server_duration_ms": summary([r["server_ms"] for r in good]),
            "start_request_ms": summary([r["post_ms"] for r in good]),
            "event_delivery_ms": summary([x for r in good for x in r["lags"]]),
            "history_list_request_ms": summary(reads),
            "server_cpu_s": round(after["cpu_s"] - before["cpu_s"], 2), "server_rss_mb": after["rss_mb"]}


async def restart_test():
    data = tempfile.mkdtemp(prefix="avx_restart_")
    server = Server(data, "--delay-ms", "3000")
    async with httpx.AsyncClient(base_url=BASE, timeout=30) as client:
        eid = (await client.post("/api/executions", json=BODY)).json()["execution_id"]
        await asyncio.sleep(1.0)
        before = (await client.get(f"/api/executions/{eid}")).json()
    server.kill()  # hard kill: no shutdown handlers run
    server = Server(data, "--delay-ms", "3000")
    try:
        async with httpx.AsyncClient(base_url=BASE, timeout=30) as client:
            response = await client.get(f"/api/executions/{eid}")
            after = response.json()
            listed = (await client.get("/api/executions")).json()
            events = (await client.get(f"/api/executions/{eid}/events")).json()
        messages = []
        try:
            async with websockets.connect(f"ws://127.0.0.1:{PORT}/api/executions/{eid}/ws") as ws:
                while len(messages) < 3:
                    m = json.loads(await asyncio.wait_for(ws.recv(), 20))
                    messages.append(m["type"] + (":" + m["snapshot"]["status"] if m["type"] == "snapshot" else
                                                 ":" + m.get("code", "") if m["type"] == "error" else ""))
        except Exception as exc:
            messages.append(type(exc).__name__)
        return {"status_before_kill": before["status"], "seq_before_kill": before["last_seq"], "http_after": response.status_code,
                "status_after": after.get("status"), "seq_after": after.get("last_seq"), "error_after": after.get("error"),
                "listed_after": any(e["execution_id"] == eid for e in listed["executions"]),
                "events_after": events.get("last_seq"), "websocket_after": messages}
    finally:
        server.kill()


async def reconnect_test():
    data = tempfile.mkdtemp(prefix="avx_reconnect_")
    server = Server(data, "--delay-ms", "700")
    try:
        async with httpx.AsyncClient(base_url=BASE, timeout=30) as client:
            eid = (await client.post("/api/executions", json=BODY)).json()["execution_id"]
            url = f"ws://127.0.0.1:{PORT}/api/executions/{eid}/ws"
            async with websockets.connect(url) as ws:
                await ws.recv()
                seen = json.loads(await ws.recv())["event"]["seq"]
                ws.transport.abort()  # drop the TCP connection without a close handshake
            await asyncio.sleep(1.6)
            began = time.perf_counter()
            async with websockets.connect(url) as ws:
                snap = json.loads(await ws.recv())["snapshot"]
                recovery_ms = (time.perf_counter() - began) * 1000
                rest = []
                while not rest or rest[-1]["event_type"] not in TERMINAL:
                    m = json.loads(await ws.recv())
                    if m["type"] == "event":
                        rest.append(m["event"])
            total = (await client.get(f"/api/executions/{eid}/events")).json()["last_seq"]
        return {"last_seq_before_drop": seen, "snapshot_seq_on_reconnect": snap["last_seq"], "missed_while_away": snap["last_seq"] - seen,
                "events_after": len(rest), "final_seq": total, "recovery_ms": round(recovery_ms, 1),
                "no_gap": [e["seq"] for e in rest] == list(range(snap["last_seq"] + 1, total + 1))}
    finally:
        server.kill()


async def main():
    report = {"date": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
              "environment": {"os": platform.platform(), "python": platform.python_version(), "logical_cpus": os.cpu_count(),
                              "cpu": platform.processor(), "client_and_server": "same machine, loopback",
                              "model": "stand-in (no provider latency)"}}
    report["restart_after_hard_kill"] = await restart_test()
    print("restart", report["restart_after_hard_kill"], flush=True)
    report["reconnect"] = await reconnect_test()
    print("reconnect", report["reconnect"], flush=True)
    for label, extra in (("history_on", []), ("history_off", ["--no-history"]), ("history_on_200ms_model", ["--delay-ms", "200"])):
        server = Server(tempfile.mkdtemp(prefix="avx_load_"), *extra)
        try:
            async with httpx.AsyncClient(base_url=BASE, timeout=30) as client:
                for _ in range(5):
                    await one_run(client)  # warm-up, not counted
            report[label] = [await load(server, c, 60 if c == 1 else 100) for c in (1, 5, 10, 20)]
        finally:
            server.kill()
        for row in report[label]:
            print(label, row["concurrency"], row["succeeded"], "/", row["runs"], "complete", row["event_complete"],
                  row["end_to_end_ms"], row["event_delivery_ms"], row["runs_per_s"], "rps", row["server_rss_mb"], "MB", flush=True)
    (OUT / "server_tests.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


asyncio.run(main())
