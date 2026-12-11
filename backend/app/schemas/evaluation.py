from typing import Any, Literal

from pydantic import BaseModel, Field


class EvalCaseIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    expected: str = Field(default="", max_length=4000, description="A reference answer.")
    must_include: list[str] = Field(default=[], max_length=20, description="Phrases the answer has to contain.")


class DatasetIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    cases: list[EvalCaseIn] = Field(min_length=1, max_length=50)
    privacy_ack: bool = False


class Dataset(BaseModel):
    id: str
    name: str
    created_at: str
    cases: list[EvalCaseIn]


class DatasetList(BaseModel):
    datasets: list[Dataset]


class EvalRunIn(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    model_assisted: bool = Field(default=False, description="Also ask a model to judge each answer (one more call per case).")
    agents: list[Literal["search", "research", "analysis", "writing", "quality"]] | None = None
    model: str | None = Field(default=None, max_length=100)
    search_depth: Literal["basic", "advanced"] | None = None
    privacy_ack: bool = Field(default=False, description="User confirmed sending questions that triggered a privacy warning.")


class ExecutionEvalIn(BaseModel):
    model_assisted: bool = Field(default=True, description="Ask a model to judge the answer (one extra call).")


class Judgement(BaseModel):
    """A model's opinion on a 1-5 scale. Not ground truth. Null = it could not judge that aspect."""

    relevance: int | None = Field(default=None, ge=1, le=5)
    factual_consistency: int | None = Field(default=None, ge=1, le=5)
    completeness: int | None = Field(default=None, ge=1, le=5)
    citation_quality: int | None = Field(default=None, ge=1, le=5)
    rationale: str = Field(default="", max_length=2000)


class EvalResult(BaseModel):
    position: int
    question: str
    expected: str
    execution_id: str | None
    status: Literal["completed", "failed", "cancelled"]
    response: str | None
    error: str | None
    duration_ms: float | None
    total_tokens: int | None
    agents: list[str]
    # deterministic checks
    must_include_total: int
    must_include_found: int | None
    missing_phrases: list[str]
    reference_term_overlap: float | None = Field(description="Share of the reference answer's words found in the "
                                                             "response. A word overlap, not a correctness score.")
    source_count: int
    cited_source_count: int | None
    invalid_citations: int | None
    quality_agent_status: str | None
    judgement: Judgement | None = None
    judgement_error: str | None = None


class EvalSummary(BaseModel):
    total: int
    done: int
    completed: int
    failed: int
    cases_with_required_phrases: int
    cases_passing_required_phrases: int
    average_reference_term_overlap: float | None
    average_duration_ms: float | None
    total_tokens: int | None
    cases_with_tokens: int
    judged: int
    average_judgement: dict[str, float | None]
    agents: dict[str, dict[str, Any]]


class EvalRun(BaseModel):
    id: str
    dataset_id: str
    label: str
    status: Literal["running", "completed", "cancelled", "interrupted"]
    model_assisted: bool
    config: dict[str, Any]
    created_at: str
    completed_at: str | None
    summary: EvalSummary
    results: list[EvalResult] = []


class EvalRunList(BaseModel):
    runs: list[EvalRun]
