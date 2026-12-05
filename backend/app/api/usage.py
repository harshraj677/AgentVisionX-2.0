"""Usage dashboard API. Mounted on the private router, so every route requires the same authentication; every query
is filtered by the caller's own owner id."""
from typing import Literal

from fastapi import Depends, Query, Request

from app.agents.registry import AGENTS
from app.auth.deps import Principal, require_user
from app.schemas.usage import AgentUsage, AgentUsageList, UsageExecutions, UsageHistory, UsageSummary
from app.usage.quota import provider_quota

async def usage_summary(request: Request, principal: Principal = Depends(require_user)) -> dict:
    store, owner = request.app.state.usage, principal.owner or ""
    by_model = store.by_model(owner)
    return {
        "totals": store.totals(owner), "executions": store.execution_counts(owner), "models": by_model,
        "quota": await provider_quota(request.app.state.settings),
        "rate_limit_errors": store.rate_limit_errors(owner),
        "persistence": store.persistence, "tracking_since": store.tracking_since(owner),
    }


async def usage_agents(request: Request, principal: Principal = Depends(require_user)) -> AgentUsageList:
    found = request.app.state.usage.by_agent(principal.owner or "")
    names = {**{a.id: a.name for a in AGENTS.values()}, "router": "Query Router"}
    return AgentUsageList(agents=[
        AgentUsage(agent_id=agent_id, name=name, uses_model=agent_id != "search",
                   **{k: v for k, v in found.get(agent_id, {}).items() if v is not None})
        for agent_id, name in names.items()
    ])


async def usage_history(
    request: Request, bucket: Literal["day", "week", "month"] = "day",
    tz_offset_minutes: int = Query(default=0, ge=-840, le=840), limit: int = Query(default=14, ge=1, le=90),
    principal: Principal = Depends(require_user),
) -> dict:
    return {"bucket": bucket, "buckets": request.app.state.usage.history(principal.owner or "", bucket, tz_offset_minutes, limit)}


async def usage_executions(
    request: Request, limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0),
    conversation_id: str | None = Query(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$"),
    principal: Principal = Depends(require_user),
) -> dict:
    store, owner = request.app.state.usage, principal.owner or ""
    return {
        "executions": store.executions(owner, limit, offset, conversation_id),
        "conversation_totals": store.totals(owner, conversation_id) if conversation_id else None,
    }


ROUTES = (
    ("/api/usage/summary", usage_summary, UsageSummary),
    ("/api/usage/agents", usage_agents, AgentUsageList),
    ("/api/usage/history", usage_history, UsageHistory),
    ("/api/usage/executions", usage_executions, UsageExecutions),
)
