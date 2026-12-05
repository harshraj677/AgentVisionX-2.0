"""Who a model call belongs to. Context variables follow asyncio tasks, so parallel agents keep their own label."""
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class UsageScope:
    owner: str  # "" in dev_header mode, which has no identity
    execution_id: str | None = None
    conversation_id: str | None = None
    workflow: str = "direct"


usage_scope: ContextVar[UsageScope | None] = ContextVar("usage_scope", default=None)
usage_agent: ContextVar[str | None] = ContextVar("usage_agent", default=None)  # agent id or "router"
