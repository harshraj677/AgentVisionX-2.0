"""Turns router activity into node logs and node output. Metadata only: never prompt or reply text."""
from app.executions.trace import NullTrace


def attempt_logger(trace: NullTrace, node_id: str):
    """Observer for ModelRouter.execute: one log line per real provider call and per result."""

    def observe(provider: str, model: str, outcome: str) -> None:
        name = f"{provider}/{model}"
        kind = "tool" if provider == "tavily" else "model"
        if outcome == "started":
            trace.log("INFO", f"Calling {name}", node_id, kind)
        elif outcome == "success":
            trace.log("INFO", f"{name} replied", node_id, kind)
        else:
            trace.log("WARNING", f"{name} failed ({outcome})", node_id, kind)

    return observe


def generation_output(outcome, info, latency_ms: int) -> dict:
    return {
        "provider": info.selected_provider, "model": outcome.result.model, "latency_ms": latency_ms,
        "reply_chars": len(outcome.result.text), "fallback_used": info.fallback_used,
        "fallback_reason": info.fallback_reason, "attempts": [a.model_dump() for a in info.attempts],
    }
