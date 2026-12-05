"""Prompt Playground: saved prompts, their versions and the runs made from them."""
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.agents import AgentsRequest
from app.schemas.chat import Usage


class PromptConfig(BaseModel):
    """The run options saved with a version: a subset of the agents request, validated by its own rules."""

    model_config = ConfigDict(extra="forbid")

    agents: list[str] | None = None
    provider: str | None = None
    model: str | None = None
    routing_policy: str | None = None
    search_depth: str | None = None
    max_sources: int | None = None
    time_range: str | None = None


class PromptVersionIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    config: PromptConfig = PromptConfig()
    privacy_ack: bool = False

    def checked_config(self) -> dict:
        config = self.config.model_dump(exclude_none=True)
        AgentsRequest(query=self.text, **config)  # raises the same validation errors as running it would
        return config


class PromptIn(PromptVersionIn):
    name: str = Field(min_length=1, max_length=100)


class PromptVersion(BaseModel):
    id: str
    version: int
    text: str
    config: PromptConfig
    created_at: str


class Prompt(BaseModel):
    id: str
    name: str
    created_at: str
    versions: list[PromptVersion]


class PromptList(BaseModel):
    prompts: list[Prompt]


class PromptRun(BaseModel):
    execution_id: str
    version_id: str
    version: int
    status: str
    created_at: str
    duration_ms: float | None
    usage: Usage | None
    models: list[str]
    agents: list[str]
    quality_status: str | None = Field(description="The Quality Agent's own verdict: a model's judgement, not ground truth.")
    revisions: int | None
    source_count: int
    response: str | None
    error: str | None


class PromptRuns(BaseModel):
    runs: list[PromptRun]
