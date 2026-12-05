from pydantic import BaseModel


class AgentPerformance(BaseModel):
    agent_id: str
    name: str
    runs: int
    completed: int
    failed: int
    cancelled: int
    success_rate: float | None
    average_duration_ms: float | None
    average_tokens: float | None
    runs_with_tokens: int
    total_tokens: int | None
    retries: int
    timeouts: int
    quality_revisions: int | None
    failure_reasons: dict[str, int]


class TrendPoint(BaseModel):
    day: str
    agent_id: str
    runs: int
    failed: int
    average_duration_ms: float | None
    average_tokens: float | None


class PerformanceOut(BaseModel):
    agents: list[AgentPerformance]
    trend: list[TrendPoint]
    executions: int
    truncated: bool
    categories: list[str]
    history_since: str | None
    retention_days: int
