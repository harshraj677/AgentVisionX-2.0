"""Execution graph data model (Phase 1). Every value here is produced by real pipeline activity.

Privacy rules that the whole model follows (same invariants as /api/chat):
  * `query` stays null until the input privacy gate has approved the text.
  * The provider's reply appears only after the response privacy scan, and only in its scanned form.
  * Errors and logs carry codes, counts and category names, never matched sensitive values or credentials.
"""
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from app.schemas.chat import ChatRequest, Usage
from app.schemas.research import ResearchRequest

WorkflowName = Literal["chat", "research"]
ExecutionStatus = Literal["pending", "running", "completed", "failed"]
NodeStatus = Literal["pending", "running", "completed", "failed", "skipped"]
EdgeStatus = Literal["pending", "active", "completed", "skipped"]
NodeType = Literal["input", "privacy", "routing", "retrieval", "generation", "validation"]
LogLevel = Literal["INFO", "WARNING", "ERROR"]
EventType = Literal[
    "execution.started", "execution.completed", "execution.failed",
    "node.started", "node.completed", "node.failed", "node.skipped", "node.log",
]


class ChatExecutionRequest(BaseModel):
    workflow: Literal["chat"]
    chat: ChatRequest


class ResearchExecutionRequest(BaseModel):
    workflow: Literal["research"]
    research: ResearchRequest


ExecutionRequest = Annotated[ChatExecutionRequest | ResearchExecutionRequest, Field(discriminator="workflow")]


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
    last_seq: int = Field(default=0, description="Sequence number of the last event reflected in this snapshot.")


class GraphNodeStatus(BaseModel):
    id: str
    name: str
    type: NodeType
    status: NodeStatus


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
    status: str | None = None
    data: dict[str, Any] = {}
