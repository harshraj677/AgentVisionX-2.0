"""Usage API responses. A null token figure means no call reported it; it never means zero."""
from typing import Literal

from pydantic import BaseModel


class TokenTotals(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    model_calls: int = 0
    calls_without_usage: int = 0


class ExecutionCounts(BaseModel):
    total: int
    completed: int
    failed: int
    cancelled: int


class ModelUsage(TokenTotals):
    provider: str
    model: str


class ProviderQuota(BaseModel):
    provider: str
    available: bool
    message: str
    unit: str | None
    used: int | None
    limit: int | None
    remaining: int | None


class UsageSummary(BaseModel):
    totals: TokenTotals
    executions: ExecutionCounts
    models: list[ModelUsage]
    quota: list[ProviderQuota]
    rate_limit_errors: int
    persistence: Literal["sqlite", "memory"]
    tracking_since: str | None


class AgentUsage(TokenTotals):
    agent_id: str  # one of the five agents, or "router"
    name: str
    uses_model: bool
    runs: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0
    average_duration_ms: float | None = None


class AgentUsageList(BaseModel):
    agents: list[AgentUsage]


class UsageBucket(TokenTotals):
    start: str
    executions: int
    by_agent: dict[str, int]


class UsageHistory(BaseModel):
    bucket: Literal["day", "week", "month"]
    buckets: list[UsageBucket]


class UsageExecution(TokenTotals):
    execution_id: str
    conversation_id: str | None
    workflow: str
    status: str
    category: str | None
    agents: list[str]
    duration_ms: float | None
    started_at: str


class UsageExecutions(BaseModel):
    executions: list[UsageExecution]
    conversation_totals: TokenTotals | None = None
