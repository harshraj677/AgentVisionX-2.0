"""Model calls for agents and the router, through the existing ModelRouter (same providers, fallback and policies)."""
import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Callable, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.errors import AppError
from app.router.classifier import TaskClassification
from app.router.router import ModelRouter, RoutedFailure, RoutingError
from app.schemas.chat import ChatMessage, Usage
from app.usage.context import usage_agent

T = TypeVar("T", bound=BaseModel)
_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.I)


@dataclass
class UsageMeter:
    """Adds up provider-reported usage. If any call reported none, the total is unavailable rather than partial."""

    calls: list[Usage] = field(default_factory=list)
    models: list[str] = field(default_factory=list)
    failed_calls: int = 0  # real provider calls that returned nothing, so reported no usage
    fallbacks: list[dict] = field(default_factory=list)  # answers a backup model wrote, and why (codes only)

    @property
    def unreported_calls(self) -> int:
        return self.failed_calls + sum(1 for u in self.calls if u.source != "provider")

    def total(self) -> Usage | None:
        if not self.calls or any(u.source != "provider" for u in self.calls):
            return None

        def add(name: str) -> int | None:
            values = [getattr(u, name) for u in self.calls]
            return None if any(v is None for v in values) else sum(values)

        return Usage(input_tokens=add("input_tokens"), output_tokens=add("output_tokens"),
                     total_tokens=add("total_tokens"), source="provider")

    def merge(self, other: "UsageMeter") -> None:
        self.calls += other.calls
        self.models += other.models
        self.failed_calls += other.failed_calls
        self.fallbacks += other.fallbacks


@dataclass(frozen=True)
class ModelChoice:
    policy: str | None
    provider: str | None
    model: str | None
    sensitive: bool


class AgentLLM:
    def __init__(self, router: ModelRouter, choice: ModelChoice, request_id: str):
        self._router, self._choice, self._request_id = router, choice, request_id

    async def text(self, system: str, prompt: str, task: TaskClassification, meter: UsageMeter,
                   observer: Callable[[str, str, str], None] | None = None) -> str:
        c = self._choice
        try:
            plan = self._router.plan(task, c.policy, c.provider, c.model, sensitive=c.sensitive, agent=usage_agent.get())
        except RoutingError as exc:
            raise AppError(exc.status_code, exc.code, exc.message, exc.details) from None
        in_flight = 0

        def observe(provider: str, model: str, result: str) -> None:
            nonlocal in_flight
            if result == "started":
                in_flight += 1
            else:
                in_flight -= 1
                if result != "success":
                    meter.failed_calls += 1
            if observer:
                observer(provider, model, result)

        try:
            outcome = await self._router.execute(
                plan, [ChatMessage(role="user", content=prompt)], self._request_id, system=system, observer=observe
            )
        except asyncio.CancelledError:  # a time limit cut the call off
            meter.failed_calls += in_flight
            raise
        except RoutedFailure as failure:
            raise AppError(failure.error.status_code, failure.error.code, failure.error.message) from None
        meter.calls.append(outcome.result.usage)
        meter.models.append(f"{outcome.selected.provider}/{outcome.result.model}")
        info = outcome.info()
        if info.fallback_used:
            meter.fallbacks.append({"agent": usage_agent.get(), "provider": outcome.selected.provider,
                                    "model": outcome.result.model, "reason": info.fallback_reason})
        return outcome.result.text


def parse_json(text: str, schema: type[T]) -> T:
    """Strict: the reply must contain one JSON object that validates. Raises agent_invalid_output otherwise."""
    body = _FENCE.sub("", text.strip())
    start, end = body.find("{"), body.rfind("}")
    try:
        if start < 0 or end <= start:
            raise ValueError("no object")
        return schema.model_validate(json.loads(body[start:end + 1]))
    except (ValueError, ValidationError):  # the reply itself is never put in the error: it is unscanned model text
        raise AppError(502, "agent_invalid_output", "The model did not return the expected structured output.") from None
