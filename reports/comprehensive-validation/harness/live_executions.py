"""REAL Gemini + Tavily: full multi-agent executions through the application's own HTTP API, one per category.
Usage: python live_executions.py [first_index] [last_index_exclusive]"""
import json
import sys
import time

from live_common import OUT, ledger, live_client, wait

RUNS = [
    ("general_knowledge", {"query": "Why is the sky blue?"}),
    ("programming_explanation", {"query": "Explain how Python's garbage collector handles reference cycles."}),
    ("technical_comparison", {"query": "Compare gRPC and REST for internal service communication and recommend one."}),
    ("research_with_sources", {"query": "Research recent developments in solid state batteries and cite sources."}),
    ("long_response", {"query": "Write a detailed, structured guide (about 900 words) to designing a rate limiter for a public API."}),
    ("multi_agent", {"query": "Look up the newest releases of React and Vue and recommend one for a new dashboard project."}),
    ("follow_up", {"query": "Which of the two would be easier to adopt for a team that only knows plain JavaScript?",
                   "follow": "multi_agent"}),
    ("search_intensive", {"query": "Find the current stable versions of PostgreSQL, Redis and Nginx and cite where each comes from.",
                          "search_depth": "advanced", "max_sources": 8}),
    ("programming_explanation_confirmed", {"query": "Explain how Python's garbage collector handles reference cycles.",
                                           "privacy_ack": True}),
]


def check_events(events: list[dict]) -> dict:
    seqs = [e["seq"] for e in events]
    return {"events": len(events), "contiguous": seqs == list(range(1, len(seqs) + 1)),
            "unique_ids": len({e["event_id"] for e in events}) == len(events),
            "terminal": events[-1]["event_type"] if events else None}


def main(first: int, last: int):
    client = live_client()
    path = OUT / "live_executions.json"
    done = json.loads(path.read_text(encoding="utf-8"))["runs"] if path.exists() else []
    for category, spec in RUNS[first:last]:
        body = {k: v for k, v in spec.items() if k != "follow"}
        if "follow" in spec:
            previous = next(r for r in done if r["category"] == spec["follow"])
            body["history"] = [{"role": "user", "content": previous["query"]},
                               {"role": "assistant", "content": previous["answer"][:6000]}]
        before = ledger()
        response = client.post("/api/executions", json={"workflow": "agents", "agents": body})
        if response.status_code != 202:
            done.append({"category": category, "query": body["query"], "start_error": response.json()})
            print(category, "START FAILED", response.status_code, response.text[:300])
            continue
        execution_id = response.json()["execution_id"]
        snap = wait(client, execution_id)
        after = ledger()
        events = client.get(f"/api/executions/{execution_id}/events").json()["events"]
        calls = client.app.state.usage.execution_calls("", execution_id) or []
        result = snap.get("result") or {}
        run = {
            "category": category, "query": body["query"], "execution_id": execution_id, "status": snap["status"],
            "created_at": snap["created_at"], "completed_at": snap["completed_at"], "duration_ms": snap["duration_ms"],
            "usage": snap["usage"], "error": snap["error"],
            "nodes": [{"agent": n["agent_id"] or n["id"], "status": n["status"], "duration_ms": n["duration_ms"],
                       "attempts": n["attempts"], "usage": n["usage"], "error": n["error"]} for n in snap["nodes"]],
            "calls": calls,
            "orchestration": snap["orchestration"],
            "result_keys": sorted(result),
            "answer": result.get("response") or "",
            "result": result,
            "event_check": check_events(events),
            "real_calls": {k: after[k] - before[k] for k in after},
        }
        done.append(run)
        path.write_text(json.dumps({"date": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "runs": done}, indent=1), encoding="utf-8")
        print(category, execution_id, snap["status"], round(snap["duration_ms"] or 0), "ms", snap["usage"],
              [f"{n['agent']}:{n['status']}" for n in run["nodes"]], run["real_calls"], run["event_check"],
              (snap["error"] or {}).get("code"), flush=True)
        time.sleep(20)  # free-tier requests-per-minute
    print("ledger", ledger())


main(int(sys.argv[1]) if len(sys.argv) > 1 else 0, int(sys.argv[2]) if len(sys.argv) > 2 else len(RUNS))
