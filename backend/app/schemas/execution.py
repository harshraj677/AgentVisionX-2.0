"""Execution graph data model (Phase 1). Every value here is produced by real pipeline activity.

Privacy rules that the whole model follows (same invariants as /api/chat):
  * `query` stays null until the input privacy gate has approved the text.
  * The provider's reply appears only after the response privacy scan, and only in its scanned form.
  * Errors and logs carry codes, counts and category names, never matched sensitive values or credentials.
"""
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from app.schemas.agents import AgentsRequest
from app.schemas.chat import ChatRequest, Usage
from app.schemas.research import ResearchRequest

WorkflowName = Literal["chat", "research", "agents"]
ExecutionStatus = Literal["pending", "running", "completed", "failed", "cancelled"]
NodeStatus = Literal["pending", "queued", "running", "completed", "failed", "skipped", "cancelled"]
EdgeStatus = Literal["pending", "active", "completed", "skipped"]
NodeType = Literal["input", "privacy", "routing", "retrieval", "generation", "validation", "agent"]
LogLevel = Literal["INFO", "WARNING", "ERROR"]
# What a log line is about, so a viewer can group them without reading the text.
LogKind = Literal["info", "step", "model", "tool", "success"]
EventType = Literal[
    "execution.started", "execution.completed", "execution.failed", "execution.cancelled",
    "node.started", "node.completed", "node.failed", "node.skipped", "node.cancelled", "node.log",
    # Multi-agent executions only (workflow "agents"). `agent.*` replaces `node.*` for agent nodes.
    "agent.queued", "agent.started", "agent.completed", "agent.failed", "agent.skipped", "agent.cancelled",
    "agent.log", "agent.retrying",
    "orchestration.plan_created", "orchestration.started", "orchestration.completed", "orchestration.failed",
    "orchestration.cancelled", "quality.review_started", "quality.review_completed",
]
TERMINAL_EVENTS = ("execution.completed", "execution.failed", "execution.cancelled")


class ChatExecutionRequest(BaseModel):
    workflow: Literal["chat"]
    chat: ChatRequest


class ResearchExecutionRequest(BaseModel):
    workflow: Literal["research"]
    research: ResearchRequest


class AgentsExecutionRequest(BaseModel):
    workflow: Literal["agents"]
    agents: AgentsRequest


ExecutionRequest = Annotated[
    ChatExecutionRequest | ResearchExecutionRequest | AgentsExecutionRequest, Field(discriminator="workflow")
]


class ExecutionError(BaseModel):
    code: str
    message: str
    status_code: int
    details: Any = Field(default=None, description="The same value-free details the direct endpoint would return.")


class NodeError(BaseModel):
    code: str
    message: str


class ExecutionNode(BaseModel):
    id: str
    execution_id: str
    name: str
    type: NodeType
    description: str
    status: NodeStatus = "pending"
    input: dict[str, Any] | None = None
    output: dict[str, Any] | None = None
    started_at: str | None = None
    completed_at: str | None = None
    duration_ms: float | None = None
    error: NodeError | None = None
    usage: Usage | None = Field(default=None, description="Provider-reported token usage only; never estimated.")
    agent_id: str | None = Field(default=None, description="Set on agent nodes only.")
    depends_on: list[str] = Field(default=[], description="Upstream node IDs (multi-agent graphs).")
    attempts: int = Field(default=0, description="Times an agent node was attempted (retries included).")


class ExecutionEdge(BaseModel):
    id: str
    source: str
    target: str
    status: EdgeStatus = "pending"


class ExecutionLog(BaseModel):
    id: int
    timestamp: str
    execution_id: str
    node_id: str | None = None
    level: LogLevel
    message: str
    kind: LogKind = "info"


class UnavailableStage(BaseModel):
    """A conceptual stage that this pipeline does not run, so it is deliberately not a node."""

    name: str
    reason: str


class ExecutionSnapshot(BaseModel):
    execution_id: str
    workflow: WorkflowName
    query: str | None = Field(default=None, description="Null until the input privacy gate approves the text.")
    status: ExecutionStatus = "pending"
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    duration_ms: float | None = None
    nodes: list[ExecutionNode]
    edges: list[ExecutionEdge]
    current_node_id: str | None = None
    error: ExecutionError | None = None
    usage: Usage | None = None
    result: dict[str, Any] | None = Field(
        default=None, description="The workflow's normal response body (ChatResponse / ResearchResponse) once completed."
    )
    logs: list[ExecutionLog] = []
    unavailable_stages: list[UnavailableStage] = []
    orchestration: dict[str, Any] | None = Field(
        default=None, description="Multi-agent only: routing decision, selected agents and execution plan."
    )
    last_seq: int = Field(default=0, description="Sequence number of the last event reflected in this snapshot.")


class ExecutionSummary(BaseModel):
    execution_id: str
    workflow: WorkflowName
    query: str | None = Field(description="Null until the input privacy gate approves the text.")
    status: ExecutionStatus
    created_at: str
    duration_ms: float | None
    agents: list[str]
    category: str | None
    usage: Usage | None
    error: NodeError | None
    source: str = Field(default="api", description="What started it: api, playground or evaluation.")


class ExecutionList(BaseModel):
    """From durable history when `persisted`; otherwise only what is still in server memory."""

    executions: list[ExecutionSummary]
    ttl_seconds: int
    total: int = 0
    persisted: bool = False
    retention_days: int | None = Field(default=None, description="Null or 0: no automatic removal.")


class GraphNodeStatus(BaseModel):
    id: str
    name: str
    type: NodeType
    status: NodeStatus
    agent_id: str | None = None
    depends_on: list[str] = []


class ExecutionGraph(BaseModel):
    execution_id: str
    workflow: WorkflowName
    status: ExecutionStatus
    current_node_id: str | None
    nodes: list[GraphNodeStatus]
    edges: list[ExecutionEdge]
    unavailable_stages: list[UnavailableStage]
    last_seq: int


class ExecutionLogs(BaseModel):
    execution_id: str
    logs: list[ExecutionLog]


class ExecutionEvent(BaseModel):
    event_id: str
    seq: int = Field(description="1, 2, 3 ... per execution. A gap means the client missed events and must re-fetch.")
    execution_id: str
    event_type: EventType
    timestamp: str
    node_id: str | None = None
    agent_id: str | None = None
    status: str | None = None
    data: dict[str, Any] = {}


class ExecutionEvents(BaseModel):
    execution_id: str
    events: list[ExecutionEvent]
    last_seq: int


class ExecutionPlanOut(BaseModel):
    execution_id: str
    orchestration: dict[str, Any] | None


class AgentDetail(BaseModel):
    execution_id: str
    agent_id: str
    name: str
    purpose: str
    selected: bool
    nodes: list[ExecutionNode] = Field(description="One per pass; a revision adds a pass.")
    logs: list[ExecutionLog]


class ExecutionAgents(BaseModel):
    execution_id: str
    agents: list[AgentDetail]
