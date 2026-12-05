import asyncio
import logging

from app.core.config import Settings
from app.core.errors import AppError
from app.executions.store import ExecutionStore
from app.executions.trace import ExecutionRecorder
from app.schemas.execution import ChatExecutionRequest, ExecutionError, ExecutionRequest, ExecutionSnapshot
from app.services.chat_service import ChatService
from app.services.research_service import ResearchService

logger = logging.getLogger("agentvision.executions")


class ExecutionService:
    """Starts a workflow in the background and records its real progress. It runs the SAME ChatService /
    ResearchService methods as the direct endpoints, so privacy gates and routing are identical."""

    def __init__(self, settings: Settings, chat: ChatService, research: ResearchService, store: ExecutionStore | None = None):
        self._settings = settings
        self._chat = chat
        self._research = research
        self.store = store or ExecutionStore(
            settings.execution_ttl_seconds, settings.execution_max_stored, settings.execution_max_active
        )
        self._tasks: set[asyncio.Task] = set()  # strong references: the loop only keeps weak ones

    def start(self, request: ExecutionRequest, owner: str | None, request_id: str) -> ExecutionSnapshot:
        record = self.store.create(request.workflow, owner)
        recorder = record.recorder
        recorder.start()
        snapshot = recorder.snapshot()
        task = asyncio.create_task(self._run(recorder, request, request_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        logger.info("execution started request_id=%s execution_id_suffix=%s workflow=%s",
                    request_id, recorder.execution_id[-6:], request.workflow)
        return snapshot

    async def _pipeline(self, recorder: ExecutionRecorder, request: ExecutionRequest, request_id: str):
        if isinstance(request, ChatExecutionRequest):
            return await self._chat.chat(request.chat, request_id, trace=recorder)
        return await self._research.research(request.research, request_id, trace=recorder)

    async def _run(self, recorder: ExecutionRecorder, request: ExecutionRequest, request_id: str) -> None:
        limit = asyncio.timeout(self._settings.execution_timeout_seconds)
        try:
            async with limit:
                response = await self._pipeline(recorder, request, request_id)
            recorder.complete(response.model_dump(mode="json"))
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
