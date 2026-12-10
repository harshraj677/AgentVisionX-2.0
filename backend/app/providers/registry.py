from app.core.config import Settings
from app.providers.base import LLMProvider
from app.providers.config_store import ProviderConfigStore
from app.providers.gemini import GeminiProvider
from app.providers.hosted import AnthropicProvider, DeepSeekProvider, OpenAIProvider, XAIProvider


class ProviderRegistry:
    """The providers the router can use. Adding one means writing an adapter and listing it here."""

    def __init__(self, settings: Settings, config: ProviderConfigStore | None = None):
        config = config or ProviderConfigStore()
        self._providers: dict[str, LLMProvider] = {
            "gemini": GeminiProvider(settings, config),
            **{cls.name: cls(settings, config) for cls in (OpenAIProvider, XAIProvider, DeepSeekProvider, AnthropicProvider)},
        }

    def get(self, name: str) -> LLMProvider | None:
        return self._providers.get(name)

    def names(self) -> list[str]:
        return list(self._providers)

    def configured_status(self) -> dict[str, bool]:
        return {name: p.is_configured() for name, p in self._providers.items()}
