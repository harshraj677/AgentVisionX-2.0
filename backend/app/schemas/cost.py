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
