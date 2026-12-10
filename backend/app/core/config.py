from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, model_validator, field_validator

from app.privacy.response_policy import ResponsePolicy
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelProfile(BaseModel):
    """Prices YOU supply (per million tokens). The app ships no prices; missing values mean "unknown"."""

    input_cost_per_mtok: float | None = Field(default=None, ge=0)
    output_cost_per_mtok: float | None = Field(default=None, ge=0)
    context_window: int | None = Field(default=None, ge=1)  # input limit in tokens; overrides what the provider reports


class Settings(BaseSettings):
    """Backend configuration, loaded from environment variables / the .env file."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_models: str = ""  # extra Gemini models the router may use (comma-separated); GEMINI_MODEL is always included

    # Other providers. A key alone does not send anything to them: each must also be enabled (in Settings after a successful
    # connection test, or listed in ROUTER_ENABLED_PROVIDERS). Model IDs are yours to choose; none are assumed.
    openai_api_key: SecretStr | None = None
    openai_model: str = ""
    openai_models: str = ""
    xai_api_key: SecretStr | None = None
    xai_model: str = ""
    xai_models: str = ""
    deepseek_api_key: SecretStr | None = None
    deepseek_model: str = ""
    deepseek_models: str = ""
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = ""
    anthropic_models: str = ""
    anthropic_max_tokens: int = Field(default=8192, ge=256, le=128_000)  # the Messages API requires a limit

    provider_timeout_seconds: float = 30
    max_message_chars: int = 8000
    max_messages: int = 40
    max_request_bytes: int = 200_000

    # Privacy engine. PRIVACY_POLICY is JSON, e.g. {"EMAIL_ADDRESS": "warn", "PERSON": "allow"}.
    privacy_policy: dict[str, Literal["allow", "warn", "redact", "block"]] = {}
    privacy_default_action: Literal["allow", "warn", "redact", "block"] = "warn"
    privacy_min_score: float = 0.4

    # Response privacy (Phase 5): what to do when the AI's REPLY contains sensitive data. Separate from the input policy.
    # RESPONSE_PRIVACY_MODE: "policy" = built-in per-category table (secrets redacted, contact data warned);
    # or one uniform action for every category: allow | warn | redact | block.
    response_privacy_mode: Literal["policy", "allow", "warn", "redact", "block"] = "policy"
    response_privacy_policy: dict[str, Literal["ignore", "allow", "warn", "redact", "block"]] = {}
    response_privacy_default_action: Literal["ignore", "allow", "warn", "redact", "block"] = "warn"
    response_privacy_max_chars: int = Field(default=200_000, ge=1000)

    # Documents / RAG (Phase 7). DATABASE_URL must point at PostgreSQL with the pgvector extension; without it the
    # document endpoints return documents_database_not_configured. Embeddings use GEMINI_API_KEY (backend only).
    database_url: SecretStr | None = None
    embedding_model: str = "gemini-embedding-001"
    # Must equal the vector column size created by the migration. pgvector HNSW indexes support at most 2000.
    embedding_dimensions: int = Field(default=768, ge=128, le=2000)
    embedding_batch_size: int = Field(default=32, ge=1, le=100)
    embedding_timeout_seconds: float = Field(default=30, gt=0, le=120)
    document_max_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    # How long an indexing job may hold its lease before it is treated as crashed. The service never goes below the
    # worst-case duration implied by the embedding timeout and chunk limits, so a running job is not recovered.
    indexing_stale_seconds: int = Field(default=900, ge=120, le=86_400)
    document_max_pages: int = Field(default=300, ge=1, le=2000)
    document_max_extracted_chars: int = Field(default=300_000, ge=1000, le=2_000_000)
    document_min_text_chars: int = Field(default=20, ge=1, le=10_000)
    document_extraction_timeout_seconds: float = Field(default=30, gt=0, le=300)  # files that need no OCR
    document_processing_timeout_seconds: float = Field(default=600, gt=0, le=3600)  # the whole read, OCR included
    document_max_image_pixels: int = Field(default=40_000_000, ge=100_000, le=100_000_000)
    document_max_concurrent_jobs: int = Field(default=2, ge=1, le=8)
    document_max_queued_jobs: int = Field(default=10, ge=1, le=100)  # per user, background uploads
    # Most text given to a model when a question is about the whole document (summaries, comparisons).
    document_context_chars: int = Field(default=24_000, ge=2000, le=200_000)

    # OCR (Tesseract, an external program). Empty TESSERACT_CMD = look on PATH and the usual Windows folder.
    ocr_enabled: bool = True
    tesseract_cmd: str = ""
    ocr_languages: str = "eng"  # joined with "+", e.g. "eng+hin"; each needs its Tesseract language data
    ocr_dpi: int = Field(default=200, ge=100, le=400)
    ocr_max_pages: int = Field(default=50, ge=0, le=500)
    ocr_page_timeout_seconds: float = Field(default=60, gt=0, le=300)
    chunk_size_chars: int = Field(default=1000, ge=200, le=4000)
    chunk_overlap_chars: int = Field(default=150, ge=0, le=2000)
    max_chunks_per_document: int = Field(default=500, ge=1, le=5000)
    rag_top_k: int = Field(default=6, ge=1, le=20)
    # Cosine similarity (-1..1) between the question and a passage embedding; passages below it are not used.
    rag_min_similarity: float = Field(default=0.45, ge=-1, le=1)
    rag_max_context_chars: int = Field(default=8000, ge=1000, le=30000)

    # Research (Phase 6): Tavily web search + grounded synthesis. Without TAVILY_API_KEY, /api/research returns
    # research_provider_not_configured. Bounds keep latency, cost and prompt size predictable.
    tavily_api_key: SecretStr | None = None
    tavily_timeout_seconds: float = Field(default=15, gt=0, le=60)
    research_max_results: int = Field(default=5, ge=1, le=10)
    research_max_source_chars: int = Field(default=1500, ge=200, le=5000)
    research_max_total_source_chars: int = Field(default=8000, ge=1000, le=30000)
    research_max_query_chars: int = Field(default=400, ge=20, le=400)
    research_default_depth: Literal["basic", "advanced"] = "basic"

    # Router (Phase 4). All optional; the defaults keep a Gemini-only setup working exactly as before.
    router_default_policy: Literal["balanced", "cost", "quality", "latency", "manual"] = "balanced"
    router_task_models: dict[
        Literal["conversation", "coding", "summarization", "reasoning", "extraction", "research", "documents"], str
    ] = {}
    model_profiles: dict[str, ModelProfile] = {}
    router_allowed_providers: str = ""  # empty = every configured provider
    router_sensitive_providers: str = ""  # providers allowed when the user confirmed a privacy warning; empty = same as allowed
    router_fallback: Literal["off", "cheaper_or_equal", "any_eligible"] = "cheaper_or_equal"
    router_max_fallbacks: int = Field(default=1, ge=0, le=4)
    router_enabled_providers: str = ""  # operator opt-in for providers other than Gemini (comma-separated)
    router_provider_priority: str = ""  # primary first, e.g. "gemini,deepseek": failover follows this order
    router_max_retries: int = Field(default=0, ge=0, le=3)  # same-model retries for temporary errors
    router_retry_base_delay_seconds: float = Field(default=1, ge=0, le=10)  # doubles on each retry
    # Provider choices saved from the Settings screen (no keys). ":memory:" keeps nothing.
    provider_config_path: str = "data/provider_config.json"
    # AUTH_MODE=oidc: the user ids (shown on the Settings screen) allowed to change provider settings. Empty = nobody.
    provider_admins: str = ""
    router_failure_threshold: int = Field(default=3, ge=1)
    router_cooldown_seconds: float = Field(default=60, ge=0)
    router_min_latency_samples: int = Field(default=3, ge=1)
    router_total_timeout_seconds: float = Field(default=80, gt=0)

    # Execution graph (in-memory, one process). Finished executions expire after the TTL.
    execution_timeout_seconds: float = Field(default=150, gt=0, le=600)
    execution_ttl_seconds: int = Field(default=3600, ge=60, le=86_400)
    execution_max_stored: int = Field(default=200, ge=1, le=5000)
    execution_max_active: int = Field(default=20, ge=1, le=500)

    # Multi-agent orchestration (Phase 2). The whole run has its own, longer limit than Chat/Research.
    orchestration_timeout_seconds: float = Field(default=300, gt=0, le=600)
    agent_timeout_seconds: float = Field(default=90, gt=0, le=300)
    agent_max_retries: int = Field(default=1, ge=0, le=3)
    agent_retry_delay_seconds: float = Field(default=1, ge=0, le=10)
    agent_max_concurrency: int = Field(default=3, ge=1, le=5)
    agent_max_revisions: int = Field(default=1, ge=0, le=3)

    # Usage dashboard: a local SQLite file holding token counts and statuses (no text). ":memory:" keeps nothing.
    usage_db_path: str = "data/usage.db"

    # Execution history for replay, evaluations and analytics. Unlike the usage file this one holds the privacy-checked
    # query and reply text. Runs older than the retention are deleted (0 keeps them). HISTORY_ENABLED=false stores none.
    history_enabled: bool = True
    history_db_path: str = "data/history.db"
    history_retention_days: int = Field(default=90, ge=0, le=3650)
    # AUTH_MODE=dev_header has no identity, so another device on the network may only read the runs started from its own
    # address; this computer reads all. True shares every run with every device that can reach the port (trusted
    # networks only). Ignored in oidc mode, where each signed-in user sees their own.
    dev_lan_shared_history: bool = False

    cors_origins: str = "http://localhost:8081,http://localhost:19006,http://localhost:3000"
    # Hostnames the API answers to (comma-separated). Empty = any (development). Production must set it (the public hostname).
    allowed_hosts: str = ""
    # In-process fixed-window rate limits per minute. IP limits apply to every route (health probes exempt); the user limit
    # applies to authenticated callers on the expensive routes (chat, research, documents, optimize, privacy).
    rate_limit_enabled: bool = True
    rate_limit_ip_per_minute: int = Field(default=240, ge=1)
    rate_limit_ip_expensive_per_minute: int = Field(default=60, ge=1)
    rate_limit_user_expensive_per_minute: int = Field(default=30, ge=1)
    log_level: str = "INFO"

    # Authentication (Phase 4.2b). AUTH_MODE=dev_header keeps the development-only X-Document-Scope behaviour (no sign-in;
    # chat and the other routes are open) and is refused unless ENVIRONMENT=development. AUTH_MODE=oidc requires a verified
    # RS256 access token from AUTH_ISSUER on every private route. There is no fallback from oidc to dev_header.
    environment: Literal["development", "production"] = "development"
    auth_mode: Literal["dev_header", "oidc"] = "dev_header"
    auth_issuer: str | None = None  # exactly the token's "iss", e.g. https://<AUTH0_DOMAIN>/ (Auth0 adds the trailing slash)
    auth_audience: str | None = None  # the Auth0 API Identifier (the token's "aud")
    auth_jwks_url: str | None = None  # default: <AUTH_ISSUER>.well-known/jwks.json
    auth_leeway_seconds: int = Field(default=30, ge=0, le=120)  # clock-skew allowance for exp/nbf
    auth_jwks_cache_seconds: int = Field(default=600, ge=60, le=86_400)
    auth_jwks_timeout_seconds: float = Field(default=5, gt=0, le=30)

    @model_validator(mode="after")
    def _check_chunking(self) -> "Settings":
        if self.chunk_overlap_chars >= self.chunk_size_chars:
            raise ValueError("CHUNK_OVERLAP_CHARS must be smaller than CHUNK_SIZE_CHARS")
        return self

    @model_validator(mode="after")
    def _check_auth(self) -> "Settings":
        if self.auth_mode == "dev_header" and self.environment != "development":
            raise ValueError("AUTH_MODE=dev_header is development-only; set AUTH_MODE=oidc (with AUTH_ISSUER and AUTH_AUDIENCE)")
        if self.auth_mode == "oidc":
            if not self.auth_issuer or not self.auth_audience:
                raise ValueError("AUTH_MODE=oidc needs AUTH_ISSUER and AUTH_AUDIENCE")
            for name, url in (("AUTH_ISSUER", self.auth_issuer), ("AUTH_JWKS_URL", self.auth_jwks_url)):
                if url and not url.startswith("https://"):  # an empty value (as in .env.example) means "not set"
                    raise ValueError(f"{name} must be an https:// URL")
        if self.environment == "production" and not self.allowed_host_list:
            raise ValueError("ENVIRONMENT=production requires ALLOWED_HOSTS (the public hostname)")
        return self

    @property
    def allowed_host_list(self) -> list[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    @property
    def jwks_url(self) -> str:
        if self.auth_jwks_url:
            return self.auth_jwks_url
        return (self.auth_issuer or "").rstrip("/") + "/.well-known/jwks.json"

    @property
    def gemini_model_list(self) -> list[str]:
        extra = [m.strip() for m in self.gemini_models.split(",") if m.strip()]
        return list(dict.fromkeys([self.gemini_model, *extra]))

    @staticmethod
    def _csv(value: str) -> list[str]:
        return [p.strip().lower() for p in value.split(",") if p.strip()]

    @property
    def allowed_providers(self) -> list[str]:
        return self._csv(self.router_allowed_providers)

    @property
    def sensitive_providers(self) -> list[str]:
        return self._csv(self.router_sensitive_providers)

    @property
    def enabled_providers(self) -> list[str]:
        return self._csv(self.router_enabled_providers)

    @property
    def provider_priority(self) -> list[str]:
        return self._csv(self.router_provider_priority)

    @property
    def provider_admin_list(self) -> list[str]:
        return [p.strip() for p in self.provider_admins.split(",") if p.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
