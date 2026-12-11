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
    ExecutionSnapshot, LogKind, LogLevel, NodeError, NodeStatus, WorkflowName,
)

MAX_TEXT_CHARS = 4000  # longest query / reply copy kept in a node
TERMINAL = ("completed", "failed", "cancelled")
NODE_TERMINAL = ("completed", "failed", "skipped", "cancelled")
# The only legal node status changes. Anything else is a bug (or a duplicate report) and is refused.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "pending": ("queued", "running", "skipped", "cancelled"),
    "queued": ("running", "skipped", "cancelled"),
    "running": ("completed", "failed", "cancelled"),
}
_EDGE_FOR_TARGET: dict[NodeStatus, EdgeStatus] = {
    "pending": "pending", "queued": "pending", "running": "active", "completed": "completed", "failed": "completed",
    "skipped": "skipped", "cancelled": "skipped",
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

    def log(self, level: LogLevel, message: str, node_id: str | None = None, kind: LogKind = "info") -> None:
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
        self.dynamic = workflow == "agents"  # nodes are added at run time and may run concurrently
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

    @classmethod
    def resume(cls, state: ExecutionSnapshot, publish: Callable[[ExecutionEvent], None]) -> "ExecutionRecorder":
        """A recorder for a stored, unfinished execution, so it can be closed with the same rules as a live one."""
        recorder = cls(state.workflow, publish=publish, execution_id=state.execution_id)
        recorder.state = state
        return recorder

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
        agent_id = next((n.agent_id for n in self.state.nodes if n.id == node_id), None) if node_id else None
        self.state.last_seq += 1
        self._publish(ExecutionEvent(
            event_id=f"evt_{uuid.uuid4().hex}", seq=self.state.last_seq, execution_id=self.execution_id,
            event_type=event_type, timestamp=utc_now(), node_id=node_id,
            agent_id=agent_id, status=status, data=data or {},
        ))

    def _execution_fields(self) -> dict[str, Any]:
        return self.state.model_dump(
            mode="json",
            include={"status", "query", "started_at", "completed_at", "duration_ms", "current_node_id", "error", "usage", "result"},
        )

    def _node_event(self, verb: str, node: ExecutionNode) -> None:
        for edge in self.state.edges:
            if edge.target == node.id:
                edge.status = _EDGE_FOR_TARGET[node.status]
        # `query` travels with node events so a live client sees it as soon as the privacy gate approves it.
        prefix = "agent" if node.agent_id else "node"
        self._emit(f"{prefix}.{verb}", node.id, node.status, {  # type: ignore[arg-type]
            "name": node.name, "node": node.model_dump(mode="json"),
            "current_node_id": self.state.current_node_id, "query": self.state.query,
        })

    def _elapsed_ms(self, key: str | None) -> float | None:
        if key not in self._timers:  # picked up after a server stop: how long it ran is not known
            return None
        return round((time.perf_counter() - self._timers[key]) * 1000, 2)

    # ---- logs ---------------------------------------------------------------------------------------------------

    def log(self, level: LogLevel, message: str, node_id: str | None = None, kind: LogKind = "info") -> None:
        if self.finished:  # nothing may follow the terminal event
            return
        entry = ExecutionLog(
            id=len(self.state.logs) + 1, timestamp=utc_now(), execution_id=self.execution_id,
            node_id=node_id, level=level, message=message, kind=kind,
        )
        self.state.logs.append(entry)
        is_agent = node_id is not None and self.node(node_id).agent_id is not None
        self._emit("agent.log" if is_agent else "node.log", node_id, None, {"log": entry.model_dump(mode="json")})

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

    def _move(self, node: ExecutionNode, status: NodeStatus) -> None:
        if status not in TRANSITIONS.get(node.status, ()):
            raise InvalidTransition(f"node '{node.id}' cannot go from {node.status} to {status}")
        node.status = status

    def _running(self) -> list[ExecutionNode]:
        return [n for n in self.state.nodes if n.status == "running"]

    def queue_node(self, node_id: str) -> None:
        """Dependencies are met; the node is waiting for a concurrency slot."""
        node = self.node(node_id)
        self._move(node, "queued")
        self._node_event("queued", node)

    def start_node(self, node_id: str, input: dict[str, Any] | None = None) -> None:
        node = self.node(node_id)
        if self.state.status != "running" or (not self.dynamic and self.state.current_node_id is not None):
            raise InvalidTransition(f"cannot start node '{node_id}'")
        self._move(node, "running")
        node.input, node.started_at, node.attempts = input, utc_now(), 1 if node.agent_id else 0
        self._timers[node_id] = time.perf_counter()
        self.state.current_node_id = node_id
        self._node_event("started", node)
        self.log("INFO", f"{node.name} started", node_id, "step")

    def retry_node(self, node_id: str, code: str) -> None:
        node = self.node(node_id)
        if node.status != "running":
            raise InvalidTransition(f"node '{node_id}' is not running")
        node.attempts += 1
        self._node_event("retrying", node)
        self.log("WARNING", f"{node.name}: retrying after {code} (attempt {node.attempts})", node_id)

    def _finish_node(self, node_id: str, status: NodeStatus) -> ExecutionNode:
        node = self.node(node_id)
        if node.status != "running":
            raise InvalidTransition(f"node '{node_id}' is not running")
        self._move(node, status)
        node.completed_at, node.duration_ms = utc_now(), self._elapsed_ms(node_id)
        others = self._running()
        self.state.current_node_id = others[-1].id if others else None
        return node

    def complete_node(self, node_id: str, output: dict[str, Any] | None = None, usage: Usage | None = None) -> None:
        node = self._finish_node(node_id, "completed")
        node.output = output
        if usage is not None and usage.source == "provider":
            node.usage = usage
            if not self.dynamic:  # a multi-agent total is set once, from every call, when the run ends
                self.state.usage = usage
        self._node_event("completed", node)
        if node.usage is not None and node.usage.total_tokens is not None:
            self.log("INFO", f"{node.name} used {node.usage.total_tokens} tokens "
                             f"(input {node.usage.input_tokens}, output {node.usage.output_tokens})", node_id, "model")
        self.log("INFO", f"{node.name} completed in {node.duration_ms:g} ms", node_id, "success")

    def fail_node(self, node_id: str, error: NodeError) -> None:
        node = self._finish_node(node_id, "failed")
        node.error = error
        self._node_event("failed", node)
        self.log("ERROR", f"{node.name} failed ({error.code}): {error.message}", node_id)

    def skip_node(self, node_id: str, reason: str = "it did not run") -> None:
        node = self.node(node_id)
        self._move(node, "skipped")
        self._node_event("skipped", node)
        self.log("WARNING", f"{node.name} skipped: {reason}", node.id)

    def _skip_pending(self) -> None:
        for node in self.state.nodes:
            if node.status in ("pending", "queued"):
                self.skip_node(node.id)

    # ---- multi-agent graph --------------------------------------------------------------------------------------

    def add_nodes(self, nodes: list[ExecutionNode], rewire: dict[str, list[str]] | None = None,
                  orchestration: dict[str, Any] | None = None, before: str | None = None) -> None:
        """Extends the graph with planned work. Edges are rebuilt from `depends_on`; `rewire` replaces the
        dependencies of existing nodes (a revision pass moves the final step behind the new review)."""
        if not self.dynamic or self.finished:
            raise InvalidTransition("this execution's graph cannot change")
        if orchestration is not None:
            self.state.orchestration = orchestration
        at = next((i for i, n in enumerate(self.state.nodes) if n.id == before), len(self.state.nodes))
        self.state.nodes[at:at] = nodes
        for node_id, deps in (rewire or {}).items():
            self.node(node_id).depends_on = deps
        fixed = [e for e in self.state.edges if not self.node(e.target).depends_on]
        self.state.edges = fixed + [
            ExecutionEdge(id=f"{dep}->{n.id}", source=dep, target=n.id, status=_EDGE_FOR_TARGET[n.status])
            for n in self.state.nodes for dep in n.depends_on
        ]
        self._emit("orchestration.plan_created", data={
            "nodes": [n.model_dump(mode="json") for n in self.state.nodes],
            "edges": [e.model_dump(mode="json") for e in self.state.edges],
            "orchestration": self.state.orchestration,
        })

    def announce(self, event_type: EventType, node_id: str | None = None, data: dict[str, Any] | None = None) -> None:
        """An orchestration or quality milestone. It changes no state by itself."""
        if not self.finished:
            self._emit(event_type, node_id, None, data)

    # ---- end of the execution -----------------------------------------------------------------------------------

    def _close(self, status: str) -> None:
        if self.dynamic:
            self._emit(f"orchestration.{status}", data={"status": status})  # type: ignore[arg-type]
        self.state.status = status  # type: ignore[assignment]
        self.state.current_node_id = None
        self.state.completed_at = utc_now()
        self.state.duration_ms = self._elapsed_ms(None)
        self._emit(f"execution.{status}", status=status, data={"execution": self._execution_fields()})  # type: ignore[arg-type]

    def complete(self, result: dict[str, Any]) -> None:
        """Linear workflows: only when every node really completed. Multi-agent: every node must have ended and the
        final step must have completed (an agent may have failed on the way; its node says so)."""
        if self.dynamic:
            unfinished = [n.id for n in self.state.nodes if n.status not in NODE_TERMINAL]
            if not any(n.id == "final_response" and n.status == "completed" for n in self.state.nodes):
                unfinished.append("final_response")
        else:
            unfinished = [n.id for n in self.state.nodes if n.status != "completed"]
        if self.state.status != "running" or unfinished:
            raise InvalidTransition(f"cannot complete execution; unfinished nodes: {unfinished}")
        self.state.result = result
        self.log("INFO", "Execution completed", kind="success")
        self._close("completed")

    def fail(self, error: ExecutionError) -> None:
        if self.finished:
            return
        if self.state.status == "pending":
            self.start()
        for node in self._running():  # interrupted mid-stage (timeout, shutdown)
            self.fail_node(node.id, NodeError(code=error.code, message=error.message))
        self._skip_pending()
        self.state.error = error
        self.log("ERROR", f"Execution failed ({error.code})")
        self._close("failed")

    def cancel(self) -> None:
        """The user stopped it: everything that has not ended becomes cancelled."""
        if self.finished:
            return
        if self.state.status == "pending":
            self.start()
        for node in self.state.nodes:
            if node.status in NODE_TERMINAL:
                continue
            if node.status == "running":
                node.completed_at, node.duration_ms = utc_now(), self._elapsed_ms(node.id)
            self._move(node, "cancelled")
            self._node_event("cancelled", node)
        self.state.error = ExecutionError(code="execution_cancelled", message="The execution was cancelled.", status_code=409)
        self.log("WARNING", "Execution cancelled by the user")
        self._close("cancelled")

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
