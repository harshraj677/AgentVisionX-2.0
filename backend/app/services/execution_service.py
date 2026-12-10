import asyncio
import logging

from app.agents.orchestrator import Orchestrator
from app.core.config import Settings
from app.core.errors import AppError
from app.executions.store import ExecutionStore
from app.executions.trace import ExecutionRecorder
from app.history.store import HistoryStore
from app.schemas.execution import (
    AgentsExecutionRequest, ChatExecutionRequest, ExecutionError, ExecutionRequest, ExecutionSnapshot,
)
from app.services.chat_service import ChatService
from app.services.research_service import ResearchService
from app.usage.context import UsageScope, usage_scope
from app.usage.store import UsageStore

logger = logging.getLogger("agentvision.executions")


class ExecutionService:
    """Starts a workflow in the background and records its real progress. It runs the SAME ChatService /
    ResearchService methods as the direct endpoints, so privacy gates and routing are identical."""

    def __init__(self, settings: Settings, chat: ChatService, research: ResearchService, store: ExecutionStore | None = None,
                 orchestrator: Orchestrator | None = None, usage: UsageStore | None = None,
                 history: HistoryStore | None = None):
        self._settings = settings
        self._chat = chat
        self._research = research
        self.orchestrator = orchestrator
        self.usage = usage or UsageStore(":memory:")
        self.history = history
        self.store = store or ExecutionStore(
            settings.execution_ttl_seconds, settings.execution_max_stored, settings.execution_max_active,
            history=history,
        )
        self._tasks: set[asyncio.Task] = set()  # strong references: the loop only keeps weak ones
        self._by_id: dict[str, asyncio.Task] = {}  # for cancellation

    def start(self, request: ExecutionRequest, owner: str | None, request_id: str,
              source: str = "api", client: str | None = None,
              documents_owner: str | None = None) -> ExecutionSnapshot:
        if source == "api" and isinstance(request, AgentsExecutionRequest) and request.agents.origin:
            source = request.agents.origin
        record = self.store.create(request.workflow, owner, source, self._run_config(request), client)
        recorder = record.recorder
        recorder.start()
        snapshot = recorder.snapshot()
        conversation_id = request.agents.conversation_id if isinstance(request, AgentsExecutionRequest) else None
        scope = UsageScope(owner or "", recorder.execution_id, conversation_id, request.workflow)
        self.usage.start_execution(recorder.execution_id, scope.owner, request.workflow, conversation_id)
        token = usage_scope.set(scope)  # the task copies the current context
        try:
            task = asyncio.create_task(self._run(recorder, request, request_id, owner, documents_owner))
        finally:
            usage_scope.reset(token)
        # Runs for every ending: completed, failed, cancelled (even before the task began) and shutdown.
        task.add_done_callback(lambda _: self.usage.finish_execution(scope.owner, recorder.snapshot()))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        execution_id = recorder.execution_id
        self._by_id[execution_id] = task
        task.add_done_callback(lambda _: self._by_id.pop(execution_id, None))
        logger.info("execution started request_id=%s execution_id_suffix=%s workflow=%s",
                    request_id, recorder.execution_id[-6:], request.workflow)
        return snapshot

    @staticmethod
    def _run_config(request: ExecutionRequest) -> dict:
        """The options a run was started with, for history. Never the query or conversation text."""
        body = getattr(request, request.workflow)
        keys = ("provider", "model", "routing_policy", "search_depth", "max_sources", "time_range", "prompt_source",
                "conversation_id", "agents", "prompt_version_id")
        return {k: v for k in keys if (v := getattr(body, k, None)) is not None}

    async def wait(self, execution_id: str) -> None:
        """Returns when the execution has ended. Cancelling the waiter does not cancel the execution."""
        task = self._by_id.get(execution_id)
        if task:
            await asyncio.wait({task})

    def cancel(self, execution_id: str, owner: str | None, request_id: str,
               client: str | None = None) -> ExecutionSnapshot:
        """Idempotent: cancelling a finished execution just returns it unchanged."""
        recorder = self.store.get(execution_id, owner, client).recorder  # someone else's execution is "not found"
        if not recorder.finished:
            recorder.cancel()  # recorded first: a task that has not started yet never runs its own handlers
            task = self._by_id.get(execution_id)
            if task:
                task.cancel()
            logger.info("execution cancelled request_id=%s execution_id_suffix=%s", request_id, execution_id[-6:])
        return recorder.snapshot()

    async def _pipeline(self, recorder: ExecutionRecorder, request: ExecutionRequest, request_id: str, owner: str | None,
                        documents_owner: str | None = None):
        if isinstance(request, ChatExecutionRequest):
            return await self._chat.chat(request.chat, request_id, trace=recorder)
        if isinstance(request, AgentsExecutionRequest):
            return await self.orchestrator.run(recorder, request.agents, request_id, owner, documents_owner)
        return await self._research.research(request.research, request_id, trace=recorder)

    async def _run(self, recorder: ExecutionRecorder, request: ExecutionRequest, request_id: str, owner: str | None,
                   documents_owner: str | None = None) -> None:
        if recorder.finished:  # cancelled before it began
            return
        limit = asyncio.timeout(self._settings.orchestration_timeout_seconds
                                if isinstance(request, AgentsExecutionRequest)
                                else self._settings.execution_timeout_seconds)
        try:
            async with limit:
                response = await self._pipeline(recorder, request, request_id, owner, documents_owner)
            if not recorder.finished:
                recorder.complete(response if isinstance(response, dict) else response.model_dump(mode="json"))
        except AppError as exc:
            recorder.fail(ExecutionError(code=exc.code, message=exc.message, status_code=exc.status_code, details=exc.details))
        except asyncio.CancelledError:
            recorder.fail(ExecutionError(
                code="execution_cancelled", message="The server stopped before the request finished.", status_code=503))
            raise
        except Exception as exc:
            if limit.expired():
                error = ExecutionError(code="execution_timeout", message="The request took too long and was stopped.", status_code=504)
            else:  # type only: an unexpected exception's text may contain prompt content or internals
                logger.error("execution crashed request_id=%s: %s", request_id, type(exc).__name__)
                error = ExecutionError(code="internal_error", message="An unexpected server error occurred.", status_code=500)
            recorder.fail(error)

    async def shutdown(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
