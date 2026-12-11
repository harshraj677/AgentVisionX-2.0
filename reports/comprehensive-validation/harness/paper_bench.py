"""Offline experiments for the AgentVision X paper.

Drives the REAL FastAPI app (orchestrator, planner, scheduler, recorder, privacy engine, WebSocket) through HTTP and
WebSocket. Only the LLM provider and the web-search client are replaced by scripted fakes (from the project's own
tests/), so no paid API is called and no network is used.

Usage:  python -I bench.py <backend_dir> <out_dir>
"""
import json
import os
import random
import statistics as st
import sys
import time
from datetime import datetime

BACKEND, OUT = sys.argv[1], sys.argv[2]
sys.path.insert(0, BACKEND)
os.environ["USAGE_DB_PATH"] = ":memory:"
os.environ["HISTORY_DB_PATH"] = ":memory:"
os.makedirs(OUT, exist_ok=True)

import asyncio  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.providers.base import ProviderError  # noqa: E402
from app.research.tavily import ResearchError  # noqa: E402
from app.router.availability import AvailabilityTracker  # noqa: E402
from tests.agent_fakes import AgentProvider, routing, verdict  # noqa: E402
from tests.research_fakes import FakeSearch, result  # noqa: E402

# Per-role latencies taken from ONE real Gemini 2.5 Flash + Tavily trace shipped with the project
# (docs/screenshots/chat-intelligence/max-execution-details.png), scaled by 1/10 to keep the runs short.
# Research Agent did not run in that trace; it is assumed equal to the Analysis Agent.
SCALE = 0.1
REAL_MS = {"router": 720, "search": 458, "analysis": 1920, "research": 1920, "writing": 2010, "quality": 731}
DELAYS = {k: v / 1000 * SCALE for k, v in REAL_MS.items()}

CONFIGS = {
    "C1 W+Q": dict(),
    "C2 A+W+Q": dict(analysis=True),
    "C3 S+W+Q": dict(search=True),
    "C4 S+R+W+Q": dict(search=True, research=True),
    "C5 S+R+A(dep)+W+Q": dict(search=True, research=True, analysis=True, uses_retrieved=True),
    "C6 S+R+A(par)+W+Q": dict(search=True, research=True, analysis=True, uses_retrieved=False),
}


class DelayedSearch(FakeSearch):
    def __init__(self, delay=0.0, p_fail=0.0, rng=None):
        super().__init__(results=[result(i) for i in range(1, 6)])
        self.delay, self.p_fail, self.rng = delay, p_fail, rng or random.Random(0)
        self.failures = 0

    async def search(self, query, *, max_results, depth, time_range):
        await asyncio.sleep(self.delay)
        if self.p_fail and self.rng.random() < self.p_fail:
            self.failures += 1
            raise ResearchError(429, "research_rate_limited", "Injected transient failure.")
        return await super().search(query, max_results=max_results, depth=depth, time_range=time_range)


class FaultyProvider(AgentProvider):
    """AgentProvider that raises a transient provider error with probability p on each call."""

    def __init__(self, p_fail=0.0, rng=None, **script):
        super().__init__(**script)
        self.p_fail, self.rng = p_fail, rng or random.Random(0)
        self.injected = 0

    async def generate(self, messages, model, system=None):
        if self.p_fail and self.rng.random() < self.p_fail:
            self.injected += 1
            await asyncio.sleep(self.delay.get("x", 0))
            raise ProviderError(429, "rate_limited", "Injected transient failure.")
        return await super().generate(messages, model, system)


def make_client(provider, search, **overrides):
    settings = Settings(_env_file=None, gemini_api_key=None, openai_api_key=None, xai_api_key=None,
                        deepseek_api_key=None, anthropic_api_key=None, rate_limit_enabled=False,
                        provider_config_path=":memory:", **{"agent_retry_delay_seconds": 0, **overrides})
    app = create_app(settings)
    app.state.registry._providers["gemini"] = provider
    client = TestClient(app, raise_server_exceptions=False)
    client.__enter__()
    app.state.orchestrator.search = search
    return client


QUERY = "Compare the latest AI models on pricing and recommend one."


def start(client, query=QUERY):
    r = client.post("/api/executions", json={"workflow": "agents", "agents": {"query": query}})
    assert r.status_code == 202, r.text
    return r.json()["execution_id"]


def wait(client, eid, timeout=60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        s = client.get(f"/api/executions/{eid}").json()
        if s["status"] in ("completed", "failed", "cancelled"):
            return s
        time.sleep(0.005)
    raise RuntimeError("timeout")


def iso(t):
    return datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()


def pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def summary(xs):
    return {"n": len(xs), "median": round(st.median(xs), 2), "p95": round(pct(xs, 0.95), 2),
            "min": round(min(xs), 2), "max": round(max(xs), 2), "mean": round(st.mean(xs), 2)}


def max_overlap(nodes):
    ev = []
    for n in nodes:
        if n["type"] == "agent" and n.get("started_at") and n.get("completed_at"):
            ev += [(iso(n["started_at"]), 1), (iso(n["completed_at"]), -1)]
    cur = best = 0
    for _, d in sorted(ev, key=lambda e: (e[0], e[1])):
        cur += d
        best = max(best, cur)
    return best


# --------------------------------------------------------------------------------------------------------------------
def e1_scheduling(runs=20):
    """Makespan vs. sum of agent durations for each routing shape, with latencies from the real trace (scaled)."""
    out = {}
    for name, flags in CONFIGS.items():
        prov = AgentProvider(router=routing(**flags), writing="Answer [1]" if flags.get("search") else "Answer")
        prov.delay = dict(DELAYS)
        client = make_client(prov, DelayedSearch(DELAYS["search"]))
        rows = []
        for _ in range(runs):
            s = wait(client, start(client))
            assert s["status"] == "completed", s.get("error")
            agents = [n for n in s["nodes"] if n["type"] == "agent"]
            rows.append({
                "makespan_ms": s["duration_ms"],
                "agent_sum_ms": sum(n["duration_ms"] for n in agents),
                "routing_ms": next(n["duration_ms"] for n in s["nodes"] if n["id"] == "agent_routing"),
                "max_parallel": max_overlap(s["nodes"]),
                "agents": [n["agent_id"] for n in agents],
                "events": s["last_seq"],
            })
        client.__exit__(None, None, None)
        sched = [r["makespan_ms"] - r["routing_ms"] for r in rows]
        out[name] = {
            "agents": rows[0]["agents"],
            "makespan_ms": summary([r["makespan_ms"] for r in rows]),
            "agent_phase_ms": summary(sched),
            "sum_agent_ms": summary([r["agent_sum_ms"] for r in rows]),
            "max_parallel_agents": max(r["max_parallel"] for r in rows),
            "events_per_run": summary([r["events"] for r in rows]),
        }
        print("E1", name, out[name]["makespan_ms"]["median"], out[name]["sum_agent_ms"]["median"],
              out[name]["max_parallel_agents"], flush=True)
    return out


def e2_overhead(runs=50):
    """Zero-latency fakes: the time left is the platform's own cost (validation, privacy scans, planning, events)."""
    out = {}
    for name in ("C1 W+Q", "C5 S+R+A(dep)+W+Q"):
        prov = AgentProvider(router=routing(**CONFIGS[name]), writing="Answer [1]" if "S" in name.split()[1] else "Answer")
        client = make_client(prov, DelayedSearch(0))
        per_node: dict[str, list] = {}
        totals = []
        for i in range(runs + 3):
            s = wait(client, start(client))
            if i < 3:  # warm-up (Presidio/spaCy first calls)
                continue
            totals.append(s["duration_ms"])
            for n in s["nodes"]:
                per_node.setdefault(n["id"], []).append(n["duration_ms"])
        client.__exit__(None, None, None)
        out[name] = {"total_ms": summary(totals), "per_node_ms": {k: summary(v) for k, v in per_node.items()}}
        print("E2", name, out[name]["total_ms"], flush=True)
    return out


def e3_events(runs=20):
    """WebSocket stream: contiguity of seq, terminal-last, replay equivalence, delivery delay."""
    out = {}
    for name in ("C1 W+Q", "C5 S+R+A(dep)+W+Q", "C6 S+R+A(par)+W+Q"):
        flags = CONFIGS[name]
        prov = AgentProvider(router=routing(**flags), writing="Answer [1]" if flags.get("search") else "Answer")
        prov.delay = dict(DELAYS)
        client = make_client(prov, DelayedSearch(DELAYS["search"]))
        contiguous = terminal_last = replay_ok = 0
        delays, counts, types = [], [], {}
        for _ in range(runs):
            eid = start(client)
            with client.websocket_connect(f"/api/executions/{eid}/ws") as ws:
                msgs = []
                while True:
                    try:
                        m = ws.receive_json()
                    except Exception:
                        break
                    m["_rx"] = time.time()
                    msgs.append(m)
                    if m["type"] == "event" and m["event"]["event_type"].startswith("execution.") and \
                            m["event"]["event_type"] != "execution.started":
                        break
            snap = msgs[0]["snapshot"]
            events = [m for m in msgs if m["type"] == "event"]
            seqs = [snap["last_seq"]] + [m["event"]["seq"] for m in events]
            contiguous += all(b == a + 1 for a, b in zip(seqs, seqs[1:]))
            terminal_last += events[-1]["event"]["event_type"] in ("execution.completed", "execution.failed")
            # replay: apply events to the first snapshot, compare node statuses with the final stored snapshot
            nodes = {n["id"]: n["status"] for n in snap["nodes"]}
            for m in events:
                e = m["event"]
                if e["event_type"] == "orchestration.plan_created":
                    for n in e["data"]["nodes"]:
                        nodes[n["id"]] = n["status"]
                elif "node" in e["data"]:
                    nodes[e["data"]["node"]["id"]] = e["data"]["node"]["status"]
                delays.append((m["_rx"] - iso(e["timestamp"])) * 1000)
                types[e["event_type"]] = types.get(e["event_type"], 0) + 1
            final = client.get(f"/api/executions/{eid}").json()
            replay_ok += nodes == {n["id"]: n["status"] for n in final["nodes"]}
            counts.append(final["last_seq"])
        client.__exit__(None, None, None)
        out[name] = {"runs": runs, "seq_contiguous": contiguous, "terminal_last": terminal_last,
                     "replay_matches_snapshot": replay_ok, "events_per_run": summary(counts),
                     "delivery_delay_ms": summary(delays),
                     "event_types_per_run": {k: round(v / runs, 2) for k, v in sorted(types.items())}}
        print("E3", name, out[name]["seq_contiguous"], out[name]["replay_matches_snapshot"],
              out[name]["delivery_delay_ms"], flush=True)
    return out


def e4_faults(levels=(0.0, 0.05, 0.1, 0.2, 0.3), runs=100):
    """Transient failure injected on every provider and search call with probability p (seeded)."""
    out = {}
    flags = CONFIGS["C5 S+R+A(dep)+W+Q"]
    for p in levels:
        rng = random.Random(1000 + int(p * 100))
        prov = FaultyProvider(p, rng, router=routing(**flags), writing="Answer [1]")
        search = DelayedSearch(0, p, rng)
        client = make_client(prov, search)
        settings = client.app.state.settings
        stats = {"completed": 0, "failed": 0, "degraded": 0, "router_fallback": 0, "quality_unverified": 0,
                 "agent_retries": 0, "usage_total_available": 0, "usage_total_equals_successful_calls": 0,
                 "unreported_equals_failed_model_calls": 0, "usage_exact_when_clean": 0, "clean_runs": 0,
                 "fail_codes": {}}
        injected_before = 0
        for _ in range(runs):
            client.app.state.router.tracker = AvailabilityTracker(settings.router_failure_threshold,
                                                                  settings.router_cooldown_seconds)
            calls_before, inj_before, sfail_before = len(prov.calls), prov.injected, search.failures
            s = wait(client, start(client))
            calls = len(prov.calls) - calls_before
            injected = prov.injected - inj_before + search.failures - sfail_before
            stats["agent_retries"] += sum(max(0, (n.get("attempts") or 0) - 1) for n in s["nodes"])
            if s["status"] == "completed":
                r = s["result"]
                stats["completed"] += 1
                stats["degraded"] += r["degraded"]
                stats["router_fallback"] += r["routing"]["source"] == "fallback"
                stats["quality_unverified"] += r["quality"]["status"] == "unverified"
                total = r["usage"]["total_tokens"]
                stats["usage_total_available"] += total is not None
                model_failures = prov.injected - inj_before
                stats["usage_total_equals_successful_calls"] += total == 15 * calls
                stats["unreported_equals_failed_model_calls"] += r["calls_without_usage"] == model_failures
                if injected == 0:
                    stats["clean_runs"] += 1
                    stats["usage_exact_when_clean"] += total == 15 * calls
            else:
                stats["failed"] += 1
                code = s["error"]["code"]
                stats["fail_codes"][code] = stats["fail_codes"].get(code, 0) + 1
        client.__exit__(None, None, None)
        stats["runs"] = runs
        stats["predicted_completion"] = round((1 - p ** 2) ** 3, 4)  # search, research, writing each get 1 retry
        out[f"p={p}"] = stats
        print("E4", p, stats, flush=True)
    return out


def e5_quality(runs=40):
    out = {}
    # (a) model reviewer rejects with probability q
    for q in (0.0, 0.25, 0.5):
        rng = random.Random(7 + int(q * 100))
        script = [verdict(approved=rng.random() >= q) for _ in range(runs * 3)]
        prov = AgentProvider(router=routing(analysis=True), writing="Answer", quality=script + [verdict()])
        client = make_client(prov, DelayedSearch(0))
        dist = {"approved": 0, "rejected": 0, "unverified": 0}
        revisions = []
        for _ in range(runs):
            s = wait(client, start(client))
            dist[s["result"]["quality"]["status"]] += 1
            revisions.append(s["result"]["quality"]["revisions"])
        client.__exit__(None, None, None)
        out[f"reject_q={q}"] = {"runs": runs, "final_status": dist, "runs_with_revision": sum(r > 0 for r in revisions),
                                "max_revisions": max(revisions)}
        print("E5a", q, out[f"reject_q={q}"], flush=True)
    # (b) the writer cites a source that does not exist ([9]); the model reviewer always approves
    prov = AgentProvider(router=routing(search=True), writing=["Draft cites [1] and [9]."] * 1 + ["Fixed draft [1]."],
                         quality=verdict(approved=True))
    client = make_client(prov, DelayedSearch(0))
    overridden = clean_final = 0
    for _ in range(runs):
        prov.script["writing"] = ["Draft cites [1] and [9].", "Fixed draft [1]."]
        s = wait(client, start(client))
        reviews = [n for n in s["nodes"] if n.get("agent_id") == "quality"]
        first = reviews[0]["output"]["structured_data"]
        overridden += (not first["approved"]) and any("point to no source" in c for c in first["citation_issues"])
        clean_final += "[9]" not in s["result"]["response"]
    client.__exit__(None, None, None)
    out["invalid_citation_injection"] = {"runs": runs, "model_approved_but_rejected_by_rule": overridden,
                                         "final_response_without_invalid_citation": clean_final}
    print("E5b", out["invalid_citation_injection"], flush=True)
    return out


def e6_router_fallback(runs=20):
    """Router model returns malformed output: the run must still complete with local rules, labelled fallback."""
    prov = AgentProvider(router="this is not json", writing="Answer [1]")
    client = make_client(prov, DelayedSearch(0))
    ok = fb = 0
    agents = None
    for _ in range(runs):
        s = wait(client, start(client))
        ok += s["status"] == "completed"
        fb += s["result"]["routing"]["source"] == "fallback" if s["status"] == "completed" else 0
        agents = s["result"]["selected_agents"] if s["status"] == "completed" else agents
    router_calls = sum(1 for r in prov.roles() if r == "router")
    client.__exit__(None, None, None)
    res = {"runs": runs, "completed": ok, "labelled_fallback": fb, "router_calls_per_run": router_calls / runs,
           "fallback_agents_for_query": agents}
    print("E6", res, flush=True)
    return res


if __name__ == "__main__":
    which = sys.argv[3:] or ["e1", "e2", "e3", "e4", "e5", "e6"]
    results = {"generated_at": datetime.now().isoformat(timespec="seconds"), "python": sys.version.split()[0],
               "delay_scale": SCALE, "real_trace_ms": REAL_MS, "query": QUERY}
    for w in which:
        results[w] = globals()[{"e1": "e1_scheduling", "e2": "e2_overhead", "e3": "e3_events", "e4": "e4_faults",
                                "e5": "e5_quality", "e6": "e6_router_fallback"}[w]]()
        with open(os.path.join(OUT, f"{w}.json"), "w") as f:
            json.dump(results[w], f, indent=2)
    print("done")
