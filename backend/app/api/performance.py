"""Per-agent figures computed from the stored execution snapshots. Every number is a count or average of something
recorded; there is no quality or accuracy score. A value that cannot be computed is null."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import Depends, Query, Request

from app.agents.registry import AGENTS
from app.api.playground import visible
from app.auth.deps import Principal, require_user
from app.schemas.performance import AgentPerformance, PerformanceOut, TrendPoint

MAX_RUNS = 2000


def _average(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def summarise(snapshots: list, tz_offset_minutes: int = 0) -> tuple[list[AgentPerformance], list[TrendPoint]]:
    passes: dict[str, list] = defaultdict(list)
    for s in snapshots:
        for node in s.nodes:
            if node.agent_id and node.started_at:  # skipped or never-started steps did not run
                passes[node.agent_id].append((s, node))
    agents, trend = [], defaultdict(list)
    for agent_id, spec in AGENTS.items():
        found = passes.get(agent_id, [])
        nodes = [n for _, n in found]
        by_status = Counter(n.status for n in nodes)
        decided = by_status["completed"] + by_status["failed"]
        tokens = [n.usage.total_tokens for n in nodes if n.usage and n.usage.total_tokens is not None]
        reasons = Counter(n.error.code for n in nodes if n.status == "failed" and n.error)
        retried = [entry.message for s, n in found for entry in s.logs
                   if entry.node_id == n.id and "retrying after" in entry.message]
        timeouts = sum("timeout" in m for m in retried) + sum(c for code, c in reasons.items() if "timeout" in code)
        if agent_id == "writing":
            revisions = sum("_rev" in n.id for n in nodes)  # rewrite passes
        elif agent_id == "quality":
            revisions = sum((n.output or {}).get("structured_data", {}).get("approved") is False for n in nodes)
        else:
            revisions = None
        agents.append(AgentPerformance(
            agent_id=agent_id, name=spec.name, runs=len(nodes), completed=by_status["completed"],
            failed=by_status["failed"], cancelled=by_status["cancelled"],
            success_rate=round(by_status["completed"] / decided, 4) if decided else None,
            average_duration_ms=_average([n.duration_ms for n in nodes if n.status == "completed" and n.duration_ms is not None]),
            average_tokens=_average(tokens), runs_with_tokens=len(tokens),
            total_tokens=sum(tokens) if tokens else None,
            retries=sum(max(0, n.attempts - 1) for n in nodes), timeouts=timeouts, quality_revisions=revisions,
            failure_reasons=dict(reasons.most_common()),
        ))
        for s, node in found:
            moment = datetime.fromisoformat(node.started_at.replace("Z", "+00:00")) + timedelta(minutes=tz_offset_minutes)
            trend[(moment.date().isoformat(), agent_id)].append(node)
    points = []
    for (day, agent_id), nodes in sorted(trend.items()):
        tokens = [n.usage.total_tokens for n in nodes if n.usage and n.usage.total_tokens is not None]
        points.append(TrendPoint(
            day=day, agent_id=agent_id, runs=len(nodes), failed=sum(n.status == "failed" for n in nodes),
            average_duration_ms=_average([n.duration_ms for n in nodes if n.status == "completed" and n.duration_ms is not None]),
            average_tokens=_average(tokens)))
    return agents, points


async def agent_performance(
    request: Request, principal: Principal = Depends(require_user),
    since: datetime | None = None, until: datetime | None = None,
    source: Literal["api", "playground", "evaluation"] | None = None,
    category: str | None = Query(default=None, pattern=r"^[a-z_]{1,40}$"),
    tz_offset_minutes: int = Query(default=0, ge=-840, le=840),
) -> PerformanceOut:
    history = request.app.state.history
    with history.transaction():
        pass  # a 503 rather than an empty page when history is off
    where, args = visible(principal)
    where += " AND workflow='agents' AND status IN ('completed','failed','cancelled')"
    for clause, value in (("created_at>=?", since), ("created_at<?", until), ("source=?", source), ("category=?", category)):
        if value:
            if isinstance(value, datetime):
                value = (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
                value = value.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            where, args = f"{where} AND {clause}", (*args, value)
    rows = history.runs_where(where, args, MAX_RUNS + 1)
    snapshots = [s for s, _ in rows[:MAX_RUNS]]
    agents, trend = summarise(snapshots, tz_offset_minutes)
    own, own_args = visible(principal)
    first = history.runs_where(f"{own} AND workflow='agents'", own_args, MAX_RUNS)
    return PerformanceOut(
        agents=agents, trend=trend, executions=len(snapshots), truncated=len(rows) > MAX_RUNS,
        categories=sorted({(s.orchestration or {}).get("routing", {}).get("task_category") for s, _ in first} - {None}),
        history_since=first[-1][1]["created_at"] if first else None, retention_days=history.retention_days)


ROUTES = (("GET", "/api/performance/agents", agent_performance, PerformanceOut, 200),)
