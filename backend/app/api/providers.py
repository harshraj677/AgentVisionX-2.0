"""Provider management for the Settings screen. Anyone signed in may look; only an administrator may change settings or
run a connection test (which is a real, billable call). Keys are never returned, only whether they are set.

Administrator: AUTH_MODE=oidc -> your user id is in PROVIDER_ADMINS. Development mode -> requests from this computer."""
import asyncio
import ipaddress
import time
from datetime import datetime, timezone

from fastapi import Depends, Request

from app.agents.registry import AGENTS
from app.auth.deps import Principal, require_user
from app.core.errors import AppError
from app.providers.base import ProviderError
from app.providers.config_store import ProviderConfig
from app.schemas.chat import ChatMessage
from app.schemas.providers import AgentSetting, ProviderOut, ProvidersOut, ProviderTestOut

_LABELS = {"gemini": "Google Gemini", "openai": "OpenAI", "xai": "xAI Grok", "deepseek": "DeepSeek",
           "anthropic": "Anthropic Claude"}


def _is_admin(request: Request, principal: Principal) -> bool:
    if principal.mode == "oidc":
        return principal.owner in request.app.state.settings.provider_admin_list
    host = request.client.host if request.client else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return True  # not a network address: an in-process caller (tests)
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback


def _require_admin(request: Request, principal: Principal) -> None:
    if not _is_admin(request, principal):
        raise AppError(403, "admin_required", "Only an administrator can change AI providers (see PROVIDER_ADMINS).")


def _cost(settings, calls: list[dict], provider: str) -> tuple[float | None, int]:
    """From MODEL_PROFILES prices only. Calls without reported usage or a price are counted, not guessed."""
    total, priced, unpriced = 0.0, 0, 0
    for row in calls:
        if row["provider"] != provider:
            continue
        profile = settings.model_profiles.get(row["model"])
        if (not profile or profile.input_cost_per_mtok is None or profile.output_cost_per_mtok is None
                or row["input_tokens"] is None or row["output_tokens"] is None):
            unpriced += 1
            continue
        priced += 1
        total += (row["input_tokens"] * profile.input_cost_per_mtok + row["output_tokens"] * profile.output_cost_per_mtok) / 1e6
    return (round(total, 6) if priced else None), unpriced


def _view(request: Request, principal: Principal) -> ProvidersOut:
    state = request.app.state
    settings, router, config_store = state.settings, state.router, state.provider_config
    owner = principal.owner or ""
    stats = state.usage.provider_stats(owner)
    calls = state.usage.calls(owner)
    snapshot = {p.name: p for p in router.snapshot().providers}
    usable = list(dict.fromkeys(c.provider for c in router.eligible()))
    providers = []
    for name in [p.name for p in router._ordered_providers()]:
        adapter = state.registry.get(name)
        info = snapshot[name]
        figures = stats.get(name, {})
        reason = router._provider_block_reason(adapter, sensitive=False)
        if reason is None and name not in usable:
            reason = "temporarily unavailable after repeated failures"
        last = router.last_success.get(name)
        cost, unpriced = _cost(settings, calls, name)
        providers.append(ProviderOut(
            name=name, label=_LABELS.get(name, name), configured=adapter.is_configured(), enabled=adapter.is_enabled(),
            key_variable=f"{name.upper()}_API_KEY", model=adapter.default_model(),
            models=[m.id for m in info.models],
            role="primary" if usable[:1] == [name] else "backup" if name in usable else "none",
            available=reason is None, unavailable_reason=reason, verified_at=config_store.verified_at(name),
            last_success_at=datetime.fromtimestamp(last, timezone.utc).isoformat(timespec="seconds") if last
            else figures.get("last_success_at"),
            average_latency_ms=figures.get("average_latency_ms"), requests=figures.get("model_calls", 0),
            failures=figures.get("failures") or 0, backup_calls=figures.get("backup_calls") or 0,
            input_tokens=figures.get("input_tokens"), output_tokens=figures.get("output_tokens"),
            total_tokens=figures.get("total_tokens"), calls_without_usage=figures.get("calls_without_usage", 0),
            estimated_cost=cost, calls_without_cost=unpriced,
            recent_errors=figures.get("recent_errors", []), recent_fallbacks=figures.get("recent_fallbacks", []),
        ))
    config = config_store.get()
    agents = [AgentSetting(agent_id=a.id, name=a.name, uses_model=a.id != "search", can_disable=a.id != "writing",
                           policy=config.agents.get(a.id)) for a in AGENTS.values()]
    admin = _is_admin(request, principal)
    return ProvidersOut(
        providers=providers, config=config, agents=agents, priority=router.priority(), can_edit=admin,
        your_user_id=principal.owner, fallback_mode=settings.router_fallback,
    )


async def list_providers(request: Request, principal: Principal = Depends(require_user)) -> ProvidersOut:
    return _view(request, principal)


async def update_providers(body: ProviderConfig, request: Request, principal: Principal = Depends(require_user)) -> ProvidersOut:
    _require_admin(request, principal)
    state = request.app.state
    store = state.provider_config
    before = store.get()
    for name, on in body.enabled.items():
        if not on or name == "gemini":
            continue
        adapter = state.registry.get(name)
        if adapter is None or not adapter.is_configured():
            raise AppError(422, "provider_not_configured", f"Set {name.upper()}_API_KEY on the server before enabling {_LABELS[name]}.")
        if not adapter.is_enabled() and not store.verified_at(name):
            raise AppError(422, "provider_not_verified", f"Run a successful connection test for {_LABELS[name]} before enabling it.")
    for name in set(body.models) | set(before.models):
        if body.models.get(name) != before.models.get(name):
            store.set_verified(name, None)  # a different model has not been tested
    store.put(body)
    return _view(request, principal)


async def test_provider(name: str, request: Request, principal: Principal = Depends(require_user)) -> ProviderTestOut:
    """One tiny real request to the provider's configured model. Sends no user data."""
    _require_admin(request, principal)
    state = request.app.state
    adapter = state.registry.get(name)
    if adapter is None:
        raise AppError(404, "unknown_provider", "There is no such provider.")
    if not adapter.is_configured():
        raise AppError(503, "provider_not_configured", f"Set {name.upper()}_API_KEY in backend/.env and restart the server.")
    model = adapter.default_model()
    if not model:
        raise AppError(422, "model_required", f"Set a model for {_LABELS.get(name, name)} first.")
    started = time.perf_counter()
    try:
        result = await asyncio.wait_for(
            adapter.generate([ChatMessage(role="user", content="Reply with the single word OK.")], model),
            state.settings.provider_timeout_seconds + 10)
    except ProviderError as exc:
        state.provider_config.set_verified(name, None)
        return ProviderTestOut(provider=name, model=model, ok=False, code=exc.code, message=exc.message)
    except (asyncio.TimeoutError, TimeoutError):
        state.provider_config.set_verified(name, None)
        return ProviderTestOut(provider=name, model=model, ok=False, code="provider_timeout", message="No answer in time.")
    when = datetime.now(timezone.utc).isoformat(timespec="seconds")
    state.provider_config.set_verified(name, when)
    state.router.tracker.record_success((name, model))
    return ProviderTestOut(provider=name, model=result.model, ok=True,
                           latency_ms=round((time.perf_counter() - started) * 1000),
                           message="The provider answered.")


ROUTES = (
    ("GET", "/api/providers", list_providers, ProvidersOut, 200),
    ("PUT", "/api/providers/config", update_providers, ProvidersOut, 200),
    ("POST", "/api/providers/{name}/test", test_provider, ProviderTestOut, 200),
)
