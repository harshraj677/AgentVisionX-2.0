from typing import Literal

from pydantic import BaseModel, Field


class PriceIn(BaseModel):
    provider: str = Field(pattern=r"^[a-z0-9_-]{1,40}$")
    model: str = Field(min_length=1, max_length=100)
    input_per_mtok: float = Field(ge=0, le=100_000)
    output_per_mtok: float = Field(ge=0, le=100_000)
    note: str = Field(min_length=1, max_length=300, description="Where the price came from (for example the pricing page and date).")
    effective_from: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class Price(PriceIn):
    id: str | None = None
    created_at: str | None = None
    origin: Literal["entered", "server_config"] = "entered"
    effective_from: str | None = None  # type: ignore[assignment]


class BudgetIn(BaseModel):
    period: Literal["day", "week", "month"]
    amount: float = Field(ge=0, le=1_000_000_000, description="0 removes the budget.")
    warn_percent: int = Field(default=80, ge=1, le=100)


class CostFigures(BaseModel):
    model_calls: int
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    estimated_cost: float | None = Field(description="Null when no call in the group could be priced.")
    priced_calls: int
    calls_without_usage: int
    calls_without_price: int


class CostGroup(CostFigures):
    key: str


class BudgetStatus(BaseModel):
    period: Literal["day", "week", "month"]
    amount: float
    warn_percent: int
    spent: float | None
    unpriced_calls: int
    percent: float | None
    state: Literal["ok", "warning", "exceeded", "unknown"]


class CallMetric(BaseModel):
    ts: str
    agent: str | None
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    outcome: str = Field(description="'success' or the failure code.")
    latency_ms: int | None
    retry: int | None
    fallback_reason: str | None
    cost: float | None = Field(description="Reported tokens x your price; null without both.")


class ModelMetric(BaseModel):
    provider: str
    model: str
    input_per_mtok: float | None
    output_per_mtok: float | None
    price_note: str | None
    context_window: int | None
    largest_input_tokens: int | None = Field(description="Biggest single request, for context-window use.")


class Alternative(BaseModel):
    """The same reported tokens at another configured model's price. A what-if, not a promise about quality or tokens."""

    agent: str
    from_model: str
    to_model: str
    current_cost: float
    alternative_cost: float
    saving: float


class ExecutionMetrics(BaseModel):
    execution_id: str
    currency: str = "USD"
    totals: CostFigures
    actual_cost: float | None = Field(
        description="Set only when every call reported usage and has a price. Computed from your prices, not an invoice.")
    by_agent: list[CostGroup]
    by_model: list[CostGroup]
    calls: list[CallMetric]
    models: list[ModelMetric]
    alternatives: list[Alternative]
    budgets: list[BudgetStatus]


class CostReport(BaseModel):
    currency: str = "USD"
    estimate: bool = True
    totals: CostFigures
    by_model: list[CostGroup]
    by_provider: list[CostGroup]
    by_agent: list[CostGroup]
    by_workflow: list[CostGroup]
    by_execution: list[CostGroup]
    trend: list[CostGroup]
    bucket: Literal["day", "week", "month"]
    prices: list[Price]
    unpriced_models: list[str]
    budgets: list[BudgetStatus]
    tracking_since: str | None
