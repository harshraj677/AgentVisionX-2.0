"""Model router: decides which configured model handles a request, and what happens if it fails.

Everything is deterministic and local. The router never calls a model to make its decision, never ranks on data it
doesn't have (unknown price/latency means "unknown", with a documented fallback to the default model), and only
ever routes to providers/models that are configured, implemented, allowed for this data, and currently healthy.
"""
import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Sequence

from app.core.config import Settings
from app.providers.base import LLMProvider, ProviderError, ProviderResult
from app.providers.config_store import ProviderConfigStore
from app.providers.registry import ProviderRegistry
from app.router.availability import AvailabilityTracker, LatencyStats, ModelKey
from app.router.classifier import TaskClassification
from app.schemas.chat import ChatMessage
from app.schemas.routing import ModelStatus, Policy, ProviderModels, RouterModelsResponse, RoutingAttempt, RoutingInfo

logger = logging.getLogger("agentvision.router")

# Provider failures after which trying a DIFFERENT model can help. A rejected key, an exhausted account, a bad request
# or a safety refusal is reported instead: switching would hide a problem that needs a person.
FALLBACK_CODES = {"provider_timeout", "provider_error", "rate_limited", "provider_overloaded", "model_not_found"}
# Temporary failures worth repeating on the same model, if retries are configured.
RETRY_CODES = {"provider_timeout", "provider_error", "rate_limited", "provider_overloaded"}

_SETUP_HINT = {
    "gemini": ("Gemini", "GEMINI_API_KEY"),
    "openai": ("OpenAI", "OPENAI_API_KEY"),
    "xai": ("xAI Grok", "XAI_API_KEY"),
    "deepseek": ("DeepSeek", "DEEPSEEK_API_KEY"),
    "anthropic": ("Anthropic Claude", "ANTHROPIC_API_KEY"),
}


class RoutingError(Exception):
    """Raised before any provider call when no valid route exists."""

    def __init__(self, status_code: int, code: str, message: str, details: object | None = None):
        super().__init__(message)
        self.status_code, self.code, self.message, self.details = status_code, code, message, details


class RoutedFailure(Exception):
    """Every permitted attempt failed. Carries the last provider error and what was tried."""

    def __init__(self, error: ProviderError, attempts: list[RoutingAttempt]):
        super().__init__(error.message)
        self.error, self.attempts = error, attempts


@dataclass(frozen=True)
class Candidate:
    provider: str
    model: str
    input_cost: float | None
    output_cost: float | None
    latency_ms: float | None
    latency_samples: int
    is_default: bool

    @property
    def key(self) -> ModelKey:
        return (self.provider, self.model)

    @property
    def cost(self) -> float | None:
        """Input + output price per million tokens: a simple, comparable proxy. None unless BOTH are configured."""
        if self.input_cost is None or self.output_cost is None:
            return None
        return self.input_cost + self.output_cost


@dataclass
class RoutePlan:
    task: TaskClassification
    policy: Policy
    ordered: list[Candidate]  # ordered[0] is the primary; the rest are potential fallbacks, best first
    reason: str
    sensitive: bool = False
    chain: bool = False  # the operator ordered the backups, so failover follows that order whatever the price
    max_retries: int = 0
    timeout: float | None = None
    max_tokens: int | None = None


@dataclass
class RouteOutcome:
    result: ProviderResult
    selected: Candidate
    plan: RoutePlan
    attempts: list[RoutingAttempt] = field(default_factory=list)
    fallback_reason: str | None = None

    def info(self) -> RoutingInfo:
        return RoutingInfo(
            task_type=self.plan.task.task_type,
            task_confidence=self.plan.task.confidence,
            routing_policy=self.plan.policy,
            selected_provider=self.selected.provider,
            selected_model=self.selected.model,
            routing_reason=self.plan.reason,
            fallback_used=self.fallback_reason is not None,
            fallback_reason=self.fallback_reason,
            attempts=self.attempts,
        )


class ModelRouter:
    def __init__(
        self,
        settings: Settings,
        registry: ProviderRegistry,
        tracker: AvailabilityTracker | None = None,
        stats: LatencyStats | None = None,
        config: ProviderConfigStore | None = None,
    ):
        self._settings = settings
        self._registry = registry
        self.config = config or ProviderConfigStore()
        self.tracker = tracker or AvailabilityTracker(settings.router_failure_threshold, settings.router_cooldown_seconds)
        self.stats = stats or LatencyStats()
        # recorder(provider, model, usage or None, outcome, **details): told once about every real provider call.
        self.recorder: Callable[..., None] = lambda *_, **__: None
        self.last_success: dict[str, float] = {}  # provider -> wall-clock time, this process only

    # ---- eligibility ---------------------------------------------------------------------------

    def provider(self, name: str) -> LLMProvider | None:
        return self._registry.get(name)

    def priority(self) -> list[str]:
        """The administrator's provider order (primary first), from Settings or ROUTER_PROVIDER_PRIORITY."""
        return list(self.config.get().priority) or self._settings.provider_priority

    def _ordered_providers(self) -> list[LLMProvider]:
        providers = [p for n in self._registry.names() if (p := self._registry.get(n))]
        order = self.priority() or self._settings.allowed_providers
        if order:  # honour the order the operator listed
            providers.sort(key=lambda p: order.index(p.name) if p.name in order else len(order))
        return providers

    def _provider_block_reason(self, p: LLMProvider, sensitive: bool) -> str | None:
        s = self._settings
        if s.allowed_providers and p.name not in s.allowed_providers:
            return "not in ROUTER_ALLOWED_PROVIDERS"
        if sensitive and s.sensitive_providers and p.name not in s.sensitive_providers:
            return "not allowed for requests containing confirmed personal data (ROUTER_SENSITIVE_PROVIDERS)"
        if not p.supports_generation:
            return "adapter not implemented yet"
        if not p.is_configured():
            return "not configured"
        if not p.is_enabled():
            return "not enabled (turn it on in Settings)"
        if not p.list_models():
            return "no model is set"
        return None

    def _candidate(self, p: LLMProvider, model: str) -> Candidate:
        profile = self._settings.model_profiles.get(model)
        latency, samples = self.stats.median((p.name, model), self._settings.router_min_latency_samples)
        return Candidate(
            provider=p.name,
            model=model,
            input_cost=profile.input_cost_per_mtok if profile else None,
            output_cost=profile.output_cost_per_mtok if profile else None,
            latency_ms=latency,
            latency_samples=samples,
            is_default=model == p.default_model(),
        )

    def eligible(self, provider: str | None = None, sensitive: bool = False) -> list[Candidate]:
        out: list[Candidate] = []
        providers = self._ordered_providers()
        if sensitive and not self._settings.sensitive_providers:
            # Confirmed personal data never moves to a backup provider unless ROUTER_SENSITIVE_PROVIDERS says it may:
            # only the first usable provider receives it, even while that one is failing.
            providers = [p for p in providers if not self._provider_block_reason(p, False)][:1]
        for p in providers:
            if provider and p.name != provider:
                continue
            if self._provider_block_reason(p, sensitive):
                continue
            for model in p.list_models():
                if self.tracker.is_available((p.name, model)):
                    out.append(self._candidate(p, model))
        return out

    def snapshot(self) -> RouterModelsResponse:
        """Everything the settings screen needs, with unknowns left as null."""
        providers: list[ProviderModels] = []
        for p in self._ordered_providers():
            block = self._provider_block_reason(p, sensitive=False)
            statuses = []
            for model in p.list_models():
                c = self._candidate(p, model)
                up = self.tracker.is_available(c.key)
                reason = block or (None if up else "temporarily unavailable after repeated failures")
                statuses.append(
                    ModelStatus(
                        id=model, is_default=c.is_default, available=reason is None, unavailable_reason=reason,
                        input_cost_per_mtok=c.input_cost, output_cost_per_mtok=c.output_cost,
                        measured_latency_ms=c.latency_ms, latency_samples=c.latency_samples,
                    )
                )
            providers.append(
                ProviderModels(
                    name=p.name, configured=p.is_configured(), implemented=p.supports_generation,
                    allowed=not (self._settings.allowed_providers and p.name not in self._settings.allowed_providers),
                    models=statuses,
                )
            )
        eligible = self.eligible()
        default = self._global_default(eligible)
        return RouterModelsResponse(
            default_policy=self._settings.router_default_policy,
            policies=["balanced", "cost", "quality", "latency", "manual"],
            fallback_mode=self._settings.router_fallback,
            default_model=default.model if default else None,
            eligible_count=len(eligible),
            providers=providers,
        )

    @staticmethod
    def _global_default(cands: Sequence[Candidate]) -> Candidate | None:
        """Default model of the first eligible provider (providers keep their configured order)."""
        if not cands:
            return None
        first_provider = cands[0].provider
        return next((c for c in cands if c.provider == first_provider and c.is_default), cands[0])

    # ---- planning --------------------------------------------------------------------------------

    def plan(
        self,
        task: TaskClassification,
        policy: Policy | None,
        provider: str | None,
        model: str | None,
        sensitive: bool,
        agent: str | None = None,
    ) -> RoutePlan:
        policy = policy or self._settings.router_default_policy
        if provider:
            self._require_usable_provider(provider)
        cands = self.eligible(provider, sensitive)

        if policy == "manual":
            plan = self._plan_manual(task, model, cands)
            plan.sensitive = sensitive
            return plan
        if not cands:
            self._raise_no_candidates(provider)
        if not provider:
            self._require_primary_not_broken(agent, sensitive)
        ordered, reason = self._rank(policy, task, cands)
        config = self.config.get()
        chain = bool(self.priority())
        if chain:  # each provider's default model first, in priority order; extra models after all of them
            ordered = sorted(ordered, key=lambda c: (not c.is_default, [x.provider for x in cands].index(c.provider)))
            mapped = self._settings.router_task_models.get(task.task_type) if task.is_known else None  # type: ignore[call-overload]
            ordered.sort(key=lambda c: c.model != mapped)
            reason = f"{policy}: provider priority puts {ordered[0].provider}/{ordered[0].model} first"
        retries = config.max_retries if config.max_retries is not None else self._settings.router_max_retries
        plan = RoutePlan(task, policy, ordered, reason, sensitive=sensitive, chain=chain, max_retries=retries)
        override = config.agents.get(agent) if agent and not provider else None
        if override:
            self._apply_agent(plan, agent, override)
        return plan

    def _apply_agent(self, plan: RoutePlan, agent: str, policy) -> None:
        """The agent's own primary and backup go first (when they are eligible for this request)."""
        plan.timeout, plan.max_tokens = policy.timeout_seconds, policy.max_output_tokens
        if policy.max_retries is not None:
            plan.max_retries = policy.max_retries
        preferred: list[Candidate] = []
        for name, model in ((policy.primary_provider, policy.primary_model), (policy.backup_provider, policy.backup_model)):
            if not name:
                continue
            match = next((c for c in plan.ordered if c.provider == name and (c.model == model if model else c.is_default)), None)
            if match is None and model:  # a model chosen for this agent that is not the provider's listed one
                p = self._registry.get(name)
                if p and any(c.provider == name for c in plan.ordered) and self.tracker.is_available((name, model)):
                    match = self._candidate(p, model)
            if match and match not in preferred:
                preferred.append(match)
        if preferred:
            plan.ordered = preferred + [c for c in plan.ordered if c not in preferred]
            plan.chain = True
            plan.reason = f"{agent} agent setting: {preferred[0].provider}/{preferred[0].model} first"

    def _require_primary_not_broken(self, agent: str | None, sensitive: bool) -> None:
        """A rejected key or exhausted account on the primary is reported for as long as the breaker holds it out.
        Without this the next call would simply not see the primary and would move to a backup without saying so."""
        override = self.config.get().agents.get(agent) if agent else None
        name = override.primary_provider if override else None
        primary = self._registry.get(name) if name else None
        if primary is None or self._provider_block_reason(primary, sensitive):
            primary = next((p for p in self._ordered_providers() if not self._provider_block_reason(p, sensitive)), None)
        if primary is None:
            return
        codes = [self.tracker.blocked_for_attention((primary.name, m)) for m in primary.list_models()]
        if codes and all(codes):
            label = _SETUP_HINT.get(primary.name, (primary.name, ""))[0]
            problem = "rejected the API key" if codes[0] == "provider_auth_error" else "reports no remaining credit or quota"
            raise RoutingError(502, codes[0], f"{label} {problem}. Fix it or turn the provider off in Settings; "
                                              "backups are not used for this kind of failure.")

    def _require_usable_provider(self, name: str) -> None:
        p = self._registry.get(name)
        if p is None:
            raise RoutingError(400, "unknown_provider", f"Unknown provider '{name}'.")
        label, env = _SETUP_HINT.get(name, (name, f"{name.upper()}_API_KEY"))
        if not p.is_configured():
            raise RoutingError(503, "provider_not_configured", f"{label} is not configured. Set {env} in backend/.env.")
        if not p.supports_generation:
            raise RoutingError(501, "provider_not_implemented", f"The {label} adapter is not implemented yet.")

    def _raise_no_candidates(self, provider: str | None) -> None:
        providers = self._ordered_providers()
        if not any(p.is_configured() and p.supports_generation for p in providers):
            raise RoutingError(
                503, "provider_not_configured", "No AI provider is configured. Set GEMINI_API_KEY in backend/.env."
            )
        raise RoutingError(
            503,
            "no_eligible_provider",
            "No configured model is eligible right now (models may be cooling down after failures, or excluded by "
            "ROUTER_ALLOWED_PROVIDERS / ROUTER_SENSITIVE_PROVIDERS). Try again shortly or adjust the configuration.",
        )

    def _plan_manual(self, task: TaskClassification, model: str | None, cands: list[Candidate]) -> RoutePlan:
        listing = {"eligible_models": [f"{c.provider}/{c.model}" for c in cands]}
        if not model:
            raise RoutingError(422, "model_required", "Manual routing needs a model. Choose one in Settings.", listing)
        matches = [c for c in cands if c.model == model]
        if not matches:
            raise RoutingError(
                422, "model_not_eligible",
                f"Model '{model}' is not a configured, available model, so it was not used. Pick another in Settings.", listing,
            )
        if len(matches) > 1:
            raise RoutingError(422, "model_ambiguous", f"Model '{model}' is offered by several providers; also set 'provider'.", listing)
        return RoutePlan(task, "manual", [matches[0]], f"manual: you selected {model}")

    def _rank(self, policy: Policy, task: TaskClassification, cands: list[Candidate]) -> tuple[list[Candidate], str]:
        default = self._global_default(cands)
        assert default is not None
        index = {c.key: i for i, c in enumerate(cands)}
        if len(cands) == 1:
            return list(cands), f"{policy}: only one eligible model ({default.model})"

        def default_first(items: list[Candidate]) -> list[Candidate]:
            return [c for c in items if c.key == default.key] + [c for c in items if c.key != default.key]

        if policy in ("quality", "balanced"):
            wanted = self._settings.router_task_models.get(task.task_type) if task.is_known else None  # type: ignore[call-overload]
            mapped = next((c for c in cands if wanted and c.model == wanted), None)
            if mapped:
                head, reason = [mapped], f"{policy}: task '{task.task_type}' is mapped to {mapped.model}"
            elif wanted:
                head, reason = [], f"{policy}: model mapped to task '{task.task_type}' ({wanted}) is unavailable; using default {default.model}"
            else:
                label = task.task_type if task.is_known else "unknown"
                head, reason = [], f"{policy}: no model mapped to task '{label}'; using default {default.model}"
            tail = [c for c in cands if c not in head]
            if policy == "balanced":
                inf = float("inf")
                tail.sort(key=lambda c: (c.key != default.key, c.cost if c.cost is not None else inf,
                                         c.latency_ms if c.latency_ms is not None else inf, index[c.key]))
            else:
                tail = default_first(tail)
            return head + tail, reason

        if policy == "cost":
            missing = [c.model for c in cands if c.cost is None]
            if missing:
                return default_first(cands), f"cost: price not configured for {', '.join(missing)} (see MODEL_PROFILES); using default {default.model}"
            ordered = sorted(cands, key=lambda c: (c.cost, index[c.key]))
            return ordered, f"cost: {ordered[0].model} has the lowest configured price"

        # latency
        missing = [c.model for c in cands if c.latency_ms is None]
        if missing:
            return default_first(cands), f"latency: not enough measurements for {', '.join(missing)}; using default {default.model}"
        ordered = sorted(cands, key=lambda c: (c.latency_ms, index[c.key]))
        return ordered, f"latency: {ordered[0].model} has the lowest measured median latency"

    # ---- execution ------------------------------------------------------------------------------

    def _next_fallback(
        self, plan: RoutePlan, failed: Candidate, exc: ProviderError, remaining: list[Candidate], used: int, started: float
    ) -> Candidate | None:
        s = self._settings
        limit = max(s.router_max_fallbacks, min(4, len({c.provider for c in plan.ordered}) - 1)) if plan.chain else s.router_max_fallbacks
        if plan.policy == "manual" or s.router_fallback == "off" or used >= limit:
            return None
        if exc.code not in FALLBACK_CODES:
            return None
        if time.monotonic() - started + s.provider_timeout_seconds > s.router_total_timeout_seconds:
            return None  # no time budget left for another attempt
        for cand in remaining:
            if not self.tracker.is_available(cand.key):
                continue
            if plan.sensitive and not s.sensitive_providers and cand.provider != failed.provider:
                continue
            if s.router_fallback == "cheaper_or_equal" and not plan.chain:
                # Never silently move to a pricier model: both prices must be known and the new one no higher.
                if failed.cost is None or cand.cost is None or cand.cost > failed.cost:
                    continue
            return cand
        return None

    async def execute(
        self, plan: RoutePlan, messages: list[ChatMessage], request_id: str, system: str | None = None,
        observer: Callable[[str, str, str], None] | None = None,
    ) -> RouteOutcome:
        """`observer(provider, model, outcome)` is told "started" before each real provider call, then "success" or
        the failure code. It only observes."""
        notify = observer or (lambda *_: None)
        started = time.monotonic()
        remaining = list(plan.ordered)
        current = remaining.pop(0)
        attempts: list[RoutingAttempt] = []
        fallback_reason: str | None = None
        used = retry = 0
        # Only passed when set, so adapters need not know about options nobody uses.
        extra = {k: v for k, v in (("system", system), ("max_tokens", plan.max_tokens)) if v}
        while True:
            provider = self._registry.get(current.provider)
            assert provider is not None
            notify(current.provider, current.model, "started")
            t0 = time.perf_counter()

            def details() -> dict:
                return {"latency_ms": round((time.perf_counter() - t0) * 1000), "task": plan.task.task_type,
                        "retry": retry, "fallback_reason": fallback_reason}

            try:
                call = provider.generate(messages, current.model, **extra)
                if plan.timeout is None:
                    result = await call
                else:
                    try:
                        result = await asyncio.wait_for(call, plan.timeout)
                    except (asyncio.TimeoutError, TimeoutError):
                        raise ProviderError(504, "provider_timeout", f"{current.provider} did not respond in time.") from None
            except asyncio.CancelledError:  # sent, but no usage will ever arrive for it
                self.recorder(current.provider, current.model, None, "cancelled", **details())
                raise
            except ProviderError as exc:
                self.recorder(current.provider, current.model, None, exc.code, **details())
                self.tracker.record_failure(current.key, exc.code)
                notify(current.provider, current.model, exc.code)
                attempts.append(RoutingAttempt(provider=current.provider, model=current.model, outcome=exc.code))
                if self._may_retry(plan, current, exc, retry, started):
                    await asyncio.sleep(self._settings.router_retry_base_delay_seconds * (2 ** retry))
                    retry += 1
                    continue
                nxt = self._next_fallback(plan, current, exc, remaining, used, started)
                logger.info(
                    "route attempt failed request_id=%s provider=%s model=%s code=%s fallback_to=%s",
                    request_id, current.provider, current.model, exc.code, f"{nxt.provider}/{nxt.model}" if nxt else None,
                )
                if nxt is None:
                    raise RoutedFailure(exc, attempts) from None
                fallback_reason = f"{current.provider}/{current.model} failed ({exc.code})"
                used += 1
                retry = 0
                remaining.remove(nxt)
                current = nxt
                continue
            self.recorder(current.provider, result.model, result.usage, "success", **details())
            notify(current.provider, current.model, "success")
            self.tracker.record_success(current.key)
            self.last_success[current.provider] = time.time()
            self.stats.record(current.key, (time.perf_counter() - t0) * 1000)
            attempts.append(RoutingAttempt(provider=current.provider, model=current.model, outcome="success"))
            return RouteOutcome(result, current, plan, attempts, fallback_reason)

    def _may_retry(self, plan: RoutePlan, current: Candidate, exc: ProviderError, retry: int, started: float) -> bool:
        if retry >= plan.max_retries or exc.code not in RETRY_CODES:
            return False
        if not self.tracker.is_available(current.key):  # the circuit breaker has opened
            return False
        s = self._settings
        wait = s.router_retry_base_delay_seconds * (2 ** retry)
        return time.monotonic() - started + wait + (plan.timeout or s.provider_timeout_seconds) <= s.router_total_timeout_seconds
