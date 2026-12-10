"""API schemas for provider management. No key or secret is ever part of them."""
from pydantic import BaseModel

from app.providers.config_store import AgentPolicy, ProviderConfig


class ProviderCallError(BaseModel):
    ts: str
    model: str
    code: str


class ProviderFallback(BaseModel):
    ts: str
    model: str
    agent: str | None
    reason: str


class ProviderOut(BaseModel):
    name: str
    label: str
    configured: bool
    enabled: bool
    key_variable: str
    model: str | None
    models: list[str]
    role: str
    available: bool
    unavailable_reason: str | None
    verified_at: str | None
    last_success_at: str | None
    average_latency_ms: float | None
    requests: int
    failures: int
    backup_calls: int
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    calls_without_usage: int
    estimated_cost: float | None
    calls_without_cost: int
    recent_errors: list[ProviderCallError]
    recent_fallbacks: list[ProviderFallback]


class AgentSetting(BaseModel):
    agent_id: str
    name: str
    uses_model: bool
    can_disable: bool
    policy: AgentPolicy | None


class ProvidersOut(BaseModel):
    providers: list[ProviderOut]
    config: ProviderConfig
    agents: list[AgentSetting]
    priority: list[str]
    can_edit: bool
    your_user_id: str | None
    fallback_mode: str


class ProviderTestOut(BaseModel):
    provider: str
    model: str
    ok: bool
    latency_ms: int | None = None
    code: str | None = None
    message: str
