"""In-process execution store and event fan-out. One server process (as deployed: uvicorn --workers 1). Live executions
are held in memory and expire after a TTL; each event is also written to the durable history (app/history), from which
older or pre-restart executions are served read-only."""
import asyncio
import time
from dataclasses import dataclass, field

from app.core.errors import AppError
from app.executions.trace import TERMINAL, ExecutionRecorder
from app.history.store import HistoryStore
from app.schemas.execution import ExecutionEvent, ExecutionSnapshot, WorkflowName

SUBSCRIBER_QUEUE_SIZE = 256  # far more than one execution emits; a consumer this far behind is dropped and re-syncs
MAX_SUBSCRIBERS_PER_EXECUTION = 5
MAX_EVENT_HISTORY = 1000  # a full multi-agent run emits far fewer
OVERFLOW = None  # queue marker: "you missed events, reconnect and take a new snapshot"


@dataclass
class ExecutionRecord:
    recorder: ExecutionRecorder
    owner: str | None  # verified owner in AUTH_MODE=oidc, else None
    created: float
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    events: list[ExecutionEvent] = field(default_factory=list)
    archived: bool = False  # read back from history; it will not change
    client: str | None = None  # dev_header: the other device that started it

    def publish(self, event: ExecutionEvent) -> None:
        if len(self.events) < MAX_EVENT_HISTORY:
            self.events.append(event)
        for queue in list(self.subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                self.subscribers.discard(queue)
                queue.get_nowait()
                queue.put_nowait(OVERFLOW)

    def subscribe(self) -> asyncio.Queue:
        """Call and take the snapshot with no `await` in between: then no event can fall between the two."""
        if len(self.subscribers) >= MAX_SUBSCRIBERS_PER_EXECUTION:
            raise AppError(429, "too_many_subscribers", "Too many live connections for this execution.")
        queue: asyncio.Queue = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_SIZE)
        self.subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self.subscribers.discard(queue)


class _ArchivedRecorder:
    """The recorder's read side, for an execution that is no longer in memory."""

    def __init__(self, state: ExecutionSnapshot) -> None:
        self.state = state
        self.execution_id = state.execution_id
        self.finished = state.status in TERMINAL

    def snapshot(self) -> ExecutionSnapshot:
        return self.state.model_copy(deep=True)


class ExecutionStore:
    def __init__(self, ttl_seconds: int, max_stored: int, max_active: int, clock=time.monotonic,
                 history: HistoryStore | None = None) -> None:
        self.history = history
        self._ttl, self._max_stored, self._max_active = ttl_seconds, max_stored, max_active
        self._clock = clock
        self._records: dict[str, ExecutionRecord] = {}  # insertion order = age

    def __len__(self) -> int:
        return len(self._records)

    def _evict(self, room_for: int = 0) -> None:
        """Drops expired executions, then the oldest finished ones beyond the cap. Running ones are never dropped."""
        now = self._clock()
        for key, record in list(self._records.items()):
            if record.recorder.finished and now - record.created > self._ttl:
                del self._records[key]
        for key, record in list(self._records.items()):
            if len(self._records) + room_for <= self._max_stored:
                break
            if record.recorder.finished:
                del self._records[key]

    def create(self, workflow: WorkflowName, owner: str | None, source: str = "api",
               config: dict | None = None, client: str | None = None) -> ExecutionRecord:
        self._evict(room_for=1)
        active = sum(1 for r in self._records.values() if not r.recorder.finished)
        if active >= self._max_active:
            raise AppError(429, "too_many_executions", "Too many requests are being processed. Try again shortly.",
                           headers={"Retry-After": "5"})
        record: ExecutionRecord

        def publish(event: ExecutionEvent) -> None:
            if self.history:
                self.history.record(event, record.recorder.snapshot)
            record.publish(event)

        recorder = ExecutionRecorder(workflow, publish=publish)
        record = ExecutionRecord(recorder=recorder, owner=owner, created=self._clock(), client=client)
        self._records[recorder.execution_id] = record
        if self.history:
            self.history.start(recorder.execution_id, owner, workflow, source, config or {}, client)
        return record

    def list(self, owner: str | None, client: str | None = None) -> list[ExecutionRecord]:
        """The caller's executions still in memory, newest first."""
        self._evict()
        return [r for r in reversed(self._records.values()) if r.owner == owner and client in (None, r.client)]

    def get(self, execution_id: str, owner: str | None, client: str | None = None) -> ExecutionRecord:
        self._evict()
        record = self._records.get(execution_id)
        if record is not None and record.owner == owner and client in (None, record.client):
            return record
        if record is None:
            archived = self.archived(execution_id, owner, client)
            if archived:
                return archived
        # someone else's ID looks exactly like a missing one
        raise AppError(404, "execution_not_found", "Execution not found. It may have expired or been removed.")

    def archived(self, execution_id: str, owner: str | None, client: str | None = None) -> ExecutionRecord | None:
        state = self.history.get(execution_id, owner, client) if self.history else None
        if state is None:
            return None
        return ExecutionRecord(recorder=_ArchivedRecorder(state), owner=owner, created=self._clock(),  # type: ignore[arg-type]
                               events=self.history.events(execution_id, owner, client=client), archived=True)

    def is_live(self, execution_id: str) -> bool:
        return execution_id in self._records
