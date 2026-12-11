"""REAL Gemini: routing accuracy on the labelled set (router call only), plus the offline fallback rules on the same set.
Usage: python live_routing.py [--smoke]"""
import asyncio
import json
import sys
import time

from live_common import OUT, ledger, live_client
from routing_dataset import CASES

from app.agents.llm import AgentLLM, ModelChoice, UsageMeter
from app.agents.router import fallback_decision, route_query
from app.usage.context import usage_agent


async def main(smoke: bool):
    client = live_client()
    router = client.app.state.router
    rows = []
    for i, (query, want_search, want_analysis) in enumerate(CASES[:1] if smoke else CASES):
        llm = AgentLLM(router, ModelChoice(None, None, None, False), f"audit-route-{i}")
        meter = UsageMeter()
        usage_agent.set("router")
        started = time.perf_counter()
        try:
            decision = await route_query(llm, query, meter)
        except Exception as exc:
            rows.append({"query": query, "error": getattr(exc, "code", type(exc).__name__)})
            print(i, "ERROR", rows[-1]["error"], flush=True)
            continue
        usage = meter.total()
        rows.append({
            "query": query, "expected": {"search": want_search, "analysis": want_analysis},
            "got": {"search": decision.needs_web_search, "analysis": decision.needs_analysis,
                    "research": decision.needs_deep_research},
            "source": decision.source, "fallback_reason": decision.fallback_reason, "category": decision.task_category,
            "latency_ms": round((time.perf_counter() - started) * 1000), "calls": len(meter.calls) + meter.failed_calls,
            "usage": usage.model_dump() if usage else None, "models": meter.models,
        })
        got = rows[-1]["got"]
        print(i, decision.source, got["search"], got["analysis"], f"(want {want_search} {want_analysis})",
              rows[-1]["latency_ms"], "ms", decision.fallback_reason or "", flush=True)
        if not smoke:
            await asyncio.sleep(6)  # stay under free-tier requests-per-minute
    if smoke:
        print(json.dumps(rows, indent=1))
        return
    offline = []
    for query, want_search, want_analysis in CASES:
        d = fallback_decision(query, "offline_check")
        offline.append({"query": query, "expected": [want_search, want_analysis], "got": [d.needs_web_search, d.needs_analysis]})
    (OUT / "live_routing.json").write_text(json.dumps({"date": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "model_router": rows,
                                                       "fallback_rules": offline, "ledger": ledger()}, indent=1))
    print("ledger", ledger())


asyncio.run(main("--smoke" in sys.argv))
