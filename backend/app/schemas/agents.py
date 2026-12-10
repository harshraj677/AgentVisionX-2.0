"""API schemas for multi-agent executions."""
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.chat import ChatMessage, ProviderName
from app.schemas.optimize import PromptSource


class AgentsRequest(BaseModel):
    query: str = Field(min_length=1)
    history: list[ChatMessage] = Field(default=[], max_length=40, description="Earlier turns of this conversation.")
    conversation_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    privacy_ack: bool = Field(default=False, description="User confirmed sending content that triggered a privacy warning.")
    prompt_source: PromptSource | None = None
    provider: ProviderName | None = None
    model: str | None = Field(default=None, max_length=100)
    routing_policy: Literal["balanced", "cost", "quality", "latency", "manual"] | None = None
    search_depth: Literal["basic", "advanced"] | None = None
    max_sources: int | None = Field(default=None, ge=1, le=10)
    time_range: Literal["day", "week", "month", "year"] | None = None
    agents: list[Literal["search", "research", "analysis", "writing", "quality"]] | None = Field(
        default=None, min_length=1, max_length=5,
        description="Choose agents instead of the router. Only the fixed five; writing and quality always run and "
                    "research brings search with it.")
    document_ids: list[str] | None = Field(
        default=None, min_length=1, max_length=10,
        description="The caller's own uploaded documents to answer from.")
    origin: Literal["playground"] | None = None
    prompt_version_id: str | None = Field(default=None, pattern=r"^pv_[0-9a-f]{32}$")

    @field_validator("agents")
    @classmethod
    def _unique(cls, value):
        return None if value is None else list(dict.fromkeys(value))


class AgentInfo(BaseModel):
    id: str
    name: str
    purpose: str
    description: str
    provider: str | None
    models: list[str]
    enabled: bool
    disabled_reason: str | None


class AgentRegistryOut(BaseModel):
    agents: list[AgentInfo]
