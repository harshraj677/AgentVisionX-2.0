"""Adapters for providers reached with their official SDKs: OpenAI, xAI and DeepSeek (OpenAI-compatible chat
completions) and Anthropic (Messages API).

SDK retries are off: the model router alone decides about retries and failover. Error text from a provider is never
passed on or logged, because it can echo the request or the key."""
import asyncio
import logging

from app.core.config import Settings
from app.providers.base import LLMProvider, ProviderError, ProviderResult
from app.providers.config_store import ProviderConfigStore
from app.schemas.chat import ChatMessage, Usage

logger = logging.getLogger("agentvision.providers")


class HostedProvider(LLMProvider):
    """Shared behaviour: configuration from the environment, opt-in, and error translation."""

    label: str
    env_key: str
    env_model: str

    def __init__(self, settings: Settings, config: ProviderConfigStore | None = None):
        self._settings = settings
        self._config = config or ProviderConfigStore()
        self._client = None

    def _key(self) -> str:
        key = getattr(self._settings, self.env_key.lower())
        return key.get_secret_value() if key else ""

    def is_configured(self) -> bool:
        return bool(self._key())

    def is_enabled(self) -> bool:
        """Off until someone turns it on: configuring a key must not start sending data (or spending money)."""
        chosen = self._config.get().enabled.get(self.name)
        if chosen is not None:
            return chosen
        s = self._settings
        return self.name in s.enabled_providers or self.name in s.allowed_providers

    def default_model(self) -> str | None:
        return self._config.get().models.get(self.name) or getattr(self._settings, self.env_model.lower()) or None

    def list_models(self) -> list[str]:
        if not self.is_configured():
            return []
        extra = getattr(self._settings, f"{self.name}_models")
        models = [self.default_model(), *(m.strip() for m in extra.split(","))]
        return list(dict.fromkeys(m for m in models if m))

    def _require(self, model: str | None) -> str:
        if not self.is_configured():
            raise ProviderError(503, "provider_not_configured", f"{self.label} is not configured. Set {self.env_key} in backend/.env.")
        chosen = model or self.default_model()
        if not chosen:
            raise ProviderError(503, "provider_not_configured", f"No model is set for {self.label}. Set {self.env_model}.")
        return chosen

    def _status_error(self, status: int, kind: str, model: str) -> ProviderError:
        logger.warning("%s API error: status=%s kind=%s", self.name, status, kind or "-")
        if status == 402 or kind in ("insufficient_quota", "billing_error"):
            return ProviderError(502, "provider_quota_exhausted", f"{self.label} reports no remaining credit or quota.")
        if status == 429:
            return ProviderError(429, "rate_limited", f"{self.label} rate limit reached. Try again later.")
        if status in (401, 403):
            return ProviderError(502, "provider_auth_error", f"{self.label} rejected the API key. Check {self.env_key}.")
        if status == 404:
            return ProviderError(502, "model_not_found", f"Model '{model}' was not found at {self.label}.")
        if status in (408, 504):
            return ProviderError(504, "provider_timeout", f"{self.label} did not respond in time.")
        if status in (503, 529):
            return ProviderError(502, "provider_overloaded", f"{self.label} is overloaded.")
        if kind in ("content_filter", "content_policy_violation"):
            return ProviderError(502, "provider_refusal", f"{self.label} declined to answer this request.")
        if 400 <= status < 500:
            return ProviderError(502, "provider_bad_request", f"{self.label} rejected the request.")
        return ProviderError(502, "provider_error", f"{self.label} returned an error (HTTP {status}).")

    async def _call(self, sdk, model: str, request):
        """Runs one SDK request with a hard time limit and translates every failure."""
        try:
            return await asyncio.wait_for(request, timeout=self._settings.provider_timeout_seconds + 5)
        except (asyncio.TimeoutError, TimeoutError, sdk.APITimeoutError):
            raise ProviderError(504, "provider_timeout", f"{self.label} did not respond in time.") from None
        except sdk.APIStatusError as exc:
            body = exc.body if isinstance(exc.body, dict) else {}
            inner = body.get("error") if isinstance(body.get("error"), dict) else body
            kind = str(inner.get("code") or inner.get("type") or "")
            raise self._status_error(exc.status_code, kind, model) from None
        except Exception as exc:  # connection failures and SDK-internal errors
            logger.warning("%s call failed: %s", self.name, type(exc).__name__)
            raise ProviderError(502, "provider_error", f"Could not reach {self.label}.") from None


def _usage(input_tokens, output_tokens, total=None) -> Usage:
    if input_tokens is None or output_tokens is None:
        return Usage()  # unavailable, never zero
    return Usage(input_tokens=input_tokens, output_tokens=output_tokens,
                 total_tokens=total if total is not None else input_tokens + output_tokens, source="provider")


class OpenAICompatibleProvider(HostedProvider):
    base_url: str | None = None
    max_tokens_parameter = "max_tokens"

    def _get_client(self):
        if self._client is None:
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI(api_key=self._key(), base_url=self.base_url,
                                       timeout=self._settings.provider_timeout_seconds, max_retries=0)
        return self._client

    async def generate(self, messages: list[ChatMessage], model: str | None, system: str | None = None,
                       max_tokens: int | None = None) -> ProviderResult:
        chosen = self._require(model)
        import openai

        turns = [{"role": "system", "content": system}] if system else []
        turns += [{"role": m.role, "content": m.content} for m in messages]
        extra = {self.max_tokens_parameter: max_tokens} if max_tokens else {}
        response = await self._call(openai, chosen, self._get_client().chat.completions.create(
            model=chosen, messages=turns, **extra))
        choice = response.choices[0] if response.choices else None
        if choice is not None and (choice.finish_reason == "content_filter" or getattr(choice.message, "refusal", None)):
            raise ProviderError(502, "provider_refusal", f"{self.label} declined to answer this request.")
        text = choice.message.content if choice is not None else None
        if not text:
            raise ProviderError(502, "empty_response", f"{self.label} returned no text.")
        u = response.usage
        usage = _usage(u.prompt_tokens, u.completion_tokens, u.total_tokens) if u else Usage()
        return ProviderResult(text=text, model=chosen, usage=usage)


class OpenAIProvider(OpenAICompatibleProvider):
    name, label, env_key, env_model = "openai", "OpenAI", "OPENAI_API_KEY", "OPENAI_MODEL"
    max_tokens_parameter = "max_completion_tokens"


class XAIProvider(OpenAICompatibleProvider):
    name, label, env_key, env_model = "xai", "xAI Grok", "XAI_API_KEY", "XAI_MODEL"
    base_url = "https://api.x.ai/v1"


class DeepSeekProvider(OpenAICompatibleProvider):
    name, label, env_key, env_model = "deepseek", "DeepSeek", "DEEPSEEK_API_KEY", "DEEPSEEK_MODEL"
    base_url = "https://api.deepseek.com"


class AnthropicProvider(HostedProvider):
    name, label, env_key, env_model = "anthropic", "Anthropic Claude", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"

    def _get_client(self):
        if self._client is None:
            from anthropic import AsyncAnthropic

            self._client = AsyncAnthropic(api_key=self._key(), base_url="https://api.anthropic.com",
                                          timeout=self._settings.provider_timeout_seconds, max_retries=0)
        return self._client

    async def generate(self, messages: list[ChatMessage], model: str | None, system: str | None = None,
                       max_tokens: int | None = None) -> ProviderResult:
        chosen = self._require(model)
        import anthropic

        extra = {"system": system} if system else {}
        response = await self._call(anthropic, chosen, self._get_client().messages.create(
            model=chosen, max_tokens=max_tokens or self._settings.anthropic_max_tokens,
            messages=[{"role": m.role, "content": m.content} for m in messages], **extra))
        if response.stop_reason == "refusal":
            raise ProviderError(502, "provider_refusal", f"{self.label} declined to answer this request.")
        text = "".join(block.text for block in response.content if block.type == "text")
        if not text:
            raise ProviderError(502, "empty_response", f"{self.label} returned no text.")
        u = response.usage
        # Cached input is reported separately; it is still input.
        cached = (getattr(u, "cache_creation_input_tokens", 0) or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0)
        usage = _usage(None if u.input_tokens is None else u.input_tokens + cached, u.output_tokens)
        return ProviderResult(text=text, model=chosen, usage=usage)
