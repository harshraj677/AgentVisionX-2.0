"""Runs a dependency graph with bounded concurrency. Knows nothing about agents."""
import asyncio
from typing import Awaitable, Callable

from app.agents.contracts import PlanStep


async def run_plan(
    steps: list[PlanStep],
    run: Callable[[PlanStep], Awaitable[bool]],  # True = completed. Must not raise except CancelledError.
    *,
    on_queued: Callable[[PlanStep], None],
    on_skipped: Callable[[PlanStep, list[str]], None],
    max_concurrency: int,
    done: dict[str, bool] | None = None,  # results of earlier passes
) -> dict[str, bool]:
    results = dict(done or {})
    pending = {s.node_id: s for s in steps}
    known = set(results) | set(pending)
    for s in steps:
        missing = [d for d in (*s.depends_on, *s.optional_depends_on) if d not in known]
        if missing:
            raise ValueError(f"step '{s.node_id}' depends on unknown steps {missing}")
    slots = asyncio.Semaphore(max_concurrency)
    running: dict[asyncio.Task, str] = {}

    async def bounded(step: PlanStep) -> bool:
        async with slots:
            return await run(step)

    try:
        while pending or running:
            progressed = False
            for nid, step in list(pending.items()):
                if any(d not in results for d in (*step.depends_on, *step.optional_depends_on)):
                    continue
                del pending[nid]
                progressed = True
                blocked = [d for d in step.depends_on if not results[d]]
                if blocked:
                    on_skipped(step, blocked)
                    results[nid] = False
                else:
                    on_queued(step)
                    running[asyncio.create_task(bounded(step))] = nid
            if progressed and pending:
                continue  # a skip may have unblocked another skip
            if not running:
                if pending:
                    raise ValueError(f"dependency cycle among {sorted(pending)}")
                break
            finished, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
            for task in finished:
                results[running.pop(task)] = task.result()
    finally:  # cancellation or a bug: never leave an agent running behind
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)
    return results
