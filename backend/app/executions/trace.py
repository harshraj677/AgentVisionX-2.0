"""How the pipeline reports what it is really doing.

Services wrap each real operation in `with trace.stage("node_id", ...)`. Entering marks the node running, leaving
normally marks it completed, and an exception marks it failed. Nothing here is timed or simulated.

`NullTrace` is the default, so /api/chat and /api/research behave exactly as before when nobody is observing.
`ExecutionRecorder` keeps the execution state and publishes one event per change. All calls happen on the event loop
(services only call it between their `asyncio.to_thread` steps), so no locking is needed.
"""
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

from app.core.errors import AppError
from app.executions.workflows import WORKFLOWS
from app.schemas.chat import Usage
from app.schemas.execution import (
    EdgeStatus, EventType, ExecutionEdge, ExecutionError, ExecutionEvent, ExecutionLog, ExecutionNode,
    ExecutionSnapshot, LogLevel, NodeError, NodeStatus, WorkflowName,
)

MAX_TEXT_CHARS = 4000  # longest query / reply copy kept in a node
TERMINAL = ("completed", "failed")
_EDGE_FOR_TARGET: dict[NodeStatus, EdgeStatus] = {
    "pending": "pending", "running": "active", "completed": "completed", "failed": "completed", "skipped": "skipped",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def clip(text: str) -> str:
    return text if len(text) <= MAX_TEXT_CHARS else f"{text[:MAX_TEXT_CHARS]}… [truncated, {len(text)} characters]"


class NodeRun:
    """What a stage may attach to its node while it runs. Callers must only pass value-safe data (see schemas)."""

    def __init__(self) -> None:
        self.output: dict[str, Any] | None = None
        self.usage: Usage | None = None


class NullTrace:
    """Observes nothing."""

    @contextmanager
    def stage(self, node_id: str, input: dict[str, Any] | None = None) -> Iterator[NodeRun]:
        yield NodeRun()

    def log(self, level: LogLevel, message: str, node_id: str | None = None) -> None:
        pass

    def approve_query(self, text: str) -> None:
        pass


NULL_TRACE = NullTrace()


class InvalidTransition(RuntimeError):
    """The pipeline reported something impossible (a bug), e.g. starting a node twice."""


class ExecutionRecorder(NullTrace):
    def __init__(
        self, workflow: WorkflowName, publish: Callable[[ExecutionEvent], None] | None = None, execution_id: str | None = None
    ) -> None:
        spec = WORKFLOWS[workflow]
        execution_id = execution_id or f"exec_{uuid.uuid4().hex}"  # 122 random bits: not guessable
        self._publish = publish or (lambda _event: None)
        self._timers: dict[str | None, float] = {}  # None = the whole execution
        self.state = ExecutionSnapshot(
            execution_id=execution_id,
            workflow=workflow,
            created_at=utc_now(),
            nodes=[
                ExecutionNode(id=n.id, execution_id=execution_id, name=n.name, type=n.type, description=n.description)
                for n in spec.nodes
            ],
            edges=[
                ExecutionEdge(id=f"{a.id}->{b.id}", source=a.id, target=b.id) for a, b in zip(spec.nodes, spec.nodes[1:])
            ],
            unavailable_stages=list(spec.unavailable),
        )

    # ---- helpers ------------------------------------------------------------------------------------------------

    @property
    def execution_id(self) -> str:
        return self.state.execution_id

    @property
    def finished(self) -> bool:
        return self.state.status in TERMINAL

    def node(self, node_id: str) -> ExecutionNode:
        for node in self.state.nodes:
            if node.id == node_id:
                return node
        raise InvalidTransition(f"unknown node '{node_id}' in workflow '{self.state.workflow}'")

    def snapshot(self) -> ExecutionSnapshot:
        return self.state.model_copy(deep=True)

    def _emit(self, event_type: EventType, node_id: str | None = None, status: str | None = None,
              data: dict[str, Any] | None = None) -> None:
        self.state.last_seq += 1
        self._publish(ExecutionEvent(
            event_id=f"evt_{uuid.uuid4().hex}", seq=self.state.last_seq, execution_id=self.execution_id,
            event_type=event_type, timestamp=utc_now(), node_id=node_id, status=status, data=data or {},
        ))

    def _execution_fields(self) -> dict[str, Any]:
        return self.state.model_dump(
            mode="json",
            include={"status", "query", "started_at", "completed_at", "duration_ms", "current_node_id", "error", "usage", "result"},
        )

    def _node_event(self, event_type: EventType, node: ExecutionNode) -> None:
        for edge in self.state.edges:
            if edge.target == node.id:
                edge.status = _EDGE_FOR_TARGET[node.status]
        # `query` travels with node events so a live client sees it as soon as the privacy gate approves it.
        self._emit(event_type, node.id, node.status, {
            "name": node.name, "node": node.model_dump(mode="json"),
            "current_node_id": self.state.current_node_id, "query": self.state.query,
        })

    def _elapsed_ms(self, key: str | None) -> float:
        return round((time.perf_counter() - self._timers[key]) * 1000, 2)

    # ---- logs ---------------------------------------------------------------------------------------------------

    def log(self, level: LogLevel, message: str, node_id: str | None = None) -> None:
        entry = ExecutionLog(
            id=len(self.state.logs) + 1, timestamp=utc_now(), execution_id=self.execution_id,
            node_id=node_id, level=level, message=message,
        )
        self.state.logs.append(entry)
        self._emit("node.log", node_id, None, {"log": entry.model_dump(mode="json")})

    # ---- lifecycle ----------------------------------------------------------------------------------------------

    def start(self) -> None:
        if self.state.status != "pending":
            raise InvalidTransition("execution already started")
        self.state.status = "running"
        self.state.started_at = utc_now()
        self._timers[None] = time.perf_counter()
        self._emit("execution.started", status="running", data={"execution": self._execution_fields()})
        self.log("INFO", "Execution started")

    def approve_query(self, text: str) -> None:
        self.state.query = clip(text)

    def start_node(self, node_id: str, input: dict[str, Any] | None = None) -> None:
        node = self.node(node_id)
        if self.state.status != "running" or node.status != "pending" or self.state.current_node_id is not None:
            raise InvalidTransition(f"cannot start node '{node_id}'")
        node.status, node.input, node.started_at = "running", input, utc_now()
        self._timers[node_id] = time.perf_counter()
        self.state.current_node_id = node_id
        self._node_event("node.started", node)
        self.log("INFO", f"{node.name} started", node_id)

    def _finish_node(self, node_id: str, status: NodeStatus) -> ExecutionNode:
        node = self.node(node_id)
        if node.status != "running":
            raise InvalidTransition(f"node '{node_id}' is not running")
        node.status, node.completed_at, node.duration_ms = status, utc_now(), self._elapsed_ms(node_id)
        self.state.current_node_id = None
        return node

    def complete_node(self, node_id: str, output: dict[str, Any] | None = None, usage: Usage | None = None) -> None:
        node = self._finish_node(node_id, "completed")
        node.output = output
        if usage is not None and usage.source == "provider":
            node.usage = self.state.usage = usage
        self._node_event("node.completed", node)
        self.log("INFO", f"{node.name} completed in {node.duration_ms:g} ms", node_id)

    def fail_node(self, node_id: str, error: NodeError) -> None:
        node = self._finish_node(node_id, "failed")
        node.error = error
        self._node_event("node.failed", node)
        self.log("ERROR", f"{node.name} failed ({error.code}): {error.message}", node_id)

    def _skip_pending(self) -> None:
        for node in self.state.nodes:
            if node.status == "pending":
                node.status = "skipped"
                self._node_event("node.skipped", node)
                self.log("WARNING", f"{node.name} skipped: it did not run", node.id)

    def _close(self, status: str) -> None:
        self.state.status = status  # type: ignore[assignment]
        self.state.current_node_id = None
        self.state.completed_at = utc_now()
        self.state.duration_ms = self._elapsed_ms(None)

    def complete(self, result: dict[str, Any]) -> None:
        """Only legal when every node really completed: a graph can never claim success otherwise."""
        unfinished = [n.id for n in self.state.nodes if n.status != "completed"]
        if self.state.status != "running" or unfinished:
            raise InvalidTransition(f"cannot complete execution; unfinished nodes: {unfinished}")
        self.state.result = result
        self.log("INFO", "Execution completed")
        self._close("completed")
        self._emit("execution.completed", status="completed", data={"execution": self._execution_fields()})

    def fail(self, error: ExecutionError) -> None:
        if self.finished:
            return
        if self.state.status == "pending":
            self.start()
        if self.state.current_node_id is not None:  # interrupted mid-stage (timeout, shutdown)
            self.fail_node(self.state.current_node_id, NodeError(code=error.code, message=error.message))
        self._skip_pending()
        self.state.error = error
        self.log("ERROR", f"Execution failed ({error.code})")
        self._close("failed")
        self._emit("execution.failed", status="failed", data={"execution": self._execution_fields()})

    @contextmanager
    def stage(self, node_id: str, input: dict[str, Any] | None = None) -> Iterator[NodeRun]:
        self.start_node(node_id, input)
        run = NodeRun()
        try:
            yield run
        except AppError as exc:  # our own errors: the message is written to be shown to users
            self.fail_node(node_id, NodeError(code=exc.code, message=exc.message))
            raise
        except Exception:  # anything else may carry internal detail, so none of it is stored
            self.fail_node(node_id, NodeError(code="internal_error", message="An unexpected server error occurred."))
            raise
        # CancelledError (timeout / shutdown) is not caught: `fail()` marks the running node with the real reason.
        self.complete_node(node_id, run.output, run.usage)
