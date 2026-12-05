"""In-process execution store and event fan-out. One server process (as deployed: uvicorn --workers 1), kept in memory
only: executions expire after a TTL and are lost on restart. Nothing here is written to disk or logged."""
import asyncio
import time
from dataclasses import dataclass, field

from app.core.errors import AppError
from app.executions.trace import ExecutionRecorder
from app.schemas.execution import ExecutionEvent, WorkflowName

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


class ExecutionStore:
    def __init__(self, ttl_seconds: int, max_stored: int, max_active: int, clock=time.monotonic) -> None:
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

    def create(self, workflow: WorkflowName, owner: str | None) -> ExecutionRecord:
        self._evict(room_for=1)
        active = sum(1 for r in self._records.values() if not r.recorder.finished)
        if active >= self._max_active:
            raise AppError(429, "too_many_executions", "Too many requests are being processed. Try again shortly.",
                           headers={"Retry-After": "5"})
        record: ExecutionRecord
        recorder = ExecutionRecorder(workflow, publish=lambda event: record.publish(event))
        record = ExecutionRecord(recorder=recorder, owner=owner, created=self._clock())
        self._records[recorder.execution_id] = record
        return record

    def list(self, owner: str | None) -> list[ExecutionRecord]:
        """The caller's executions still in memory, newest first."""
        self._evict()
        return [r for r in reversed(self._records.values()) if r.owner == owner]

    def get(self, execution_id: str, owner: str | None) -> ExecutionRecord:
        self._evict()
        record = self._records.get(execution_id)
        if record is None or record.owner != owner:  # someone else's ID looks exactly like a missing one
            raise AppError(404, "execution_not_found", "Execution not found. It may have expired or the server restarted.")
        return record
