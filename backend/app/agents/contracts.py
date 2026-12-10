"""The one contract every agent follows, and the context shared by one execution."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.chat import Usage

AgentId = Literal["search", "research", "analysis", "writing", "quality"]


class SourceReference(BaseModel):
    id: int
    title: str
    url: str
    domain: str
    snippet: str | None = None
    published_date: str | None = None
    retrieved_at: str
    flags: list[str] = []
    score: float | None = None  # relevance as the search service reported it
    # Untrusted page text for downstream prompts. Excluded from every serialisation, so it never reaches the client.
    evidence: str = Field(default="", exclude=True, repr=False)


class AgentError(BaseModel):
    code: str
    message: str
    status_code: int = 500


class AgentOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_id: str
    agent_id: AgentId
    status: Literal["completed", "failed"]
    result: str = Field(default="", description="Readable result, already privacy-checked.")
    structured_data: dict[str, Any] = {}
    source_references: list[SourceReference] = []
    error: AgentError | None = None
    started_at: str
    completed_at: str
    duration_ms: float = Field(ge=0)
    token_usage: Usage | None = Field(default=None, description="Only when the provider reported it for every call.")
    metadata: dict[str, Any] = {}


class AgentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_id: str
    agent_id: AgentId
    user_query: str
    context: dict[str, Any] = {}
    upstream_outputs: dict[AgentId, AgentOutput] = {}
    relevant_metadata: dict[str, Any] = {}


class RoutingDecision(BaseModel):
    selected_agents: list[AgentId]
    needs_web_search: bool
    needs_deep_research: bool
    needs_analysis: bool
    analysis_uses_retrieved_information: bool
    search_query: str | None = None
    reasoning: str
    task_category: str = "general"
    source: Literal["model", "fallback", "manual"] = "model"
    fallback_reason: str | None = None


class PlanStep(BaseModel):
    node_id: str
    agent_id: AgentId
    depends_on: list[str] = Field(default=[], description="Required: if one does not complete, this step is skipped.")
    optional_depends_on: list[str] = Field(default=[], description="Waited for, but their failure does not block.")


class ExecutionContext(BaseModel):
    """Everything known about one execution. Lives in memory for that run only. Holds no keys or tokens."""

    execution_id: str
    user_id: str | None = Field(default=None, repr=False)
    query: str
    routing: RoutingDecision | None = None
    plan: list[PlanStep] = []
    inputs: dict[str, AgentInput] = {}  # by node id
    outputs: dict[str, AgentOutput] = {}  # by node id
    sources: list[SourceReference] = []
    errors: dict[str, AgentError] = {}  # by node id
    metadata: dict[str, Any] = {}
    final_response: str | None = None
    quality: dict[str, Any] | None = None
