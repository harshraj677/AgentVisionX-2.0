"""Provider choices made on the Settings screen: priority, which providers are on, model IDs and per-agent overrides.
Saved as a small JSON file. It never holds API keys; those come only from the environment."""
import json
import logging
import os
import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.chat import ProviderName

logger = logging.getLogger("agentvision.providers")

AgentName = Literal["search", "research", "analysis", "writing", "quality"]
_MODEL_ID = r"^[A-Za-z0-9._:/\-]{1,100}$"


class AgentPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    primary_provider: ProviderName | None = None
    primary_model: str | None = Field(default=None, pattern=_MODEL_ID)
    backup_provider: ProviderName | None = None
    backup_model: str | None = Field(default=None, pattern=_MODEL_ID)
    timeout_seconds: float | None = Field(default=None, ge=5, le=300)
    max_retries: int | None = Field(default=None, ge=0, le=3)
    max_output_tokens: int | None = Field(default=None, ge=256, le=128_000)


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    priority: list[ProviderName] = Field(default=[], description="Primary first, then backups, in order.")
    enabled: dict[ProviderName, bool] = {}
    models: dict[ProviderName, str] = Field(default={}, description="Model ID per provider, overriding the environment.")
    max_retries: int | None = Field(default=None, ge=0, le=3)
    agents: dict[AgentName, AgentPolicy] = {}

    @field_validator("priority")
    @classmethod
    def _unique(cls, value):
        return list(dict.fromkeys(value))

    @field_validator("models")
    @classmethod
    def _model_ids(cls, value):
        import re

        cleaned = {k: v.strip() for k, v in value.items() if v.strip()}
        if any(not re.match(_MODEL_ID, v) for v in cleaned.values()):
            raise ValueError("a model ID contains unsupported characters")
        return cleaned


class _Stored(BaseModel):
    config: ProviderConfig = ProviderConfig()
    verified: dict[str, str] = {}  # provider -> when a connection test last succeeded


class ProviderConfigStore:
    def __init__(self, path: str = ":memory:"):
        self._path = None if path == ":memory:" else Path(path)
        self._lock = threading.Lock()
        self._data: _Stored | None = None

    def _load(self) -> _Stored:
        if self._data is None:
            self._data = _Stored()
            if self._path and self._path.exists():
                try:
                    self._data = _Stored.model_validate_json(self._path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:  # never guess: fall back to the environment's configuration
                    logger.warning("provider settings could not be read (%s); using environment defaults", type(exc).__name__)
        return self._data

    def _save(self) -> None:
        if not self._path:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self._data.model_dump(mode="json"), indent=2), encoding="utf-8")
        os.replace(temporary, self._path)

    def get(self) -> ProviderConfig:
        with self._lock:
            return self._load().config

    def put(self, config: ProviderConfig) -> None:
        with self._lock:
            self._load().config = config
            self._save()

    def verified_at(self, provider: str) -> str | None:
        with self._lock:
            return self._load().verified.get(provider)

    def set_verified(self, provider: str, when: str | None) -> None:
        with self._lock:
            data = self._load()
            if when:
                data.verified[provider] = when
            else:
                data.verified.pop(provider, None)
            self._save()
