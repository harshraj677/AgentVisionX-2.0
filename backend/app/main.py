import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from functools import lru_cache

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

from app.agents.orchestrator import Orchestrator
from app.api.executions import ws_router
from app.api.routes import VERSION, public_router, router
from app.usage.store import UsageStore
from app.history.store import HistoryStore
from app.auth.oidc import OidcVerifier
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.hardening import EXEMPT_PATHS, HSTS, SECURITY_HEADERS, RateLimiter, client_ip, is_expensive, rate_limited_response
from app.privacy.detector import PrivacyDetector
from app.providers.config_store import ProviderConfigStore
from app.providers.registry import ProviderRegistry
from app.router.router import ModelRouter
from app.services.chat_service import ChatService
from app.services.optimizer_service import OptimizerService
from app.services.privacy_service import PrivacyService
from app.services.response_privacy_service import ResponsePrivacyService
from app.research.tavily import TavilyClient
from app.documents.embeddings import GeminiEmbeddingProvider
from app.documents.store import PostgresDocumentStore
from app.services.document_service import DocumentService
from app.services.evaluation_service import EvaluationService
from app.services.execution_service import ExecutionService
from app.services.research_service import ResearchService


@lru_cache
def shared_detector(min_score: float) -> PrivacyDetector:
    """One Presidio engine per process (loading it is slow); app instances in tests share it."""
    return PrivacyDetector(min_score=min_score)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Third-party loggers that can emit analysed text or request details at DEBUG: keep them quiet whatever LOG_LEVEL is.
    for noisy in ("presidio-analyzer", "presidio_analyzer", "google_genai", "google.genai", "httpx", "httpcore",
                  "openai", "anthropic", "httpx2", "httpcore2", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Load the NLP model at startup so the first request isn't slow.
        await asyncio.to_thread(app.state.privacy.detector.warm_up)
        # One content-free startup summary (flags and states only; never keys, URLs or credentials), so a log
        # reader can tell "not configured" from "configured but unreachable" without opening .env.
        try:
            database = await asyncio.wait_for(app.state.documents.readiness(), timeout=6)
        except Exception as exc:
            database = f"check_failed:{type(exc).__name__}"
        logging.getLogger("agentvision.startup").info(
            "startup version=%s providers=%s research_configured=%s embedding_configured=%s database=%s",
            VERSION, app.state.registry.configured_status(), app.state.research.search.is_configured(),
            app.state.documents.embedder.is_configured(), database,
        )
        if app.state.documents.ocr.status()[0] is None:
            logging.getLogger("agentvision.startup").warning("OCR unavailable: %s", app.state.documents.ocr.status()[1])
        interrupted = await asyncio.to_thread(app.state.history.recover_interrupted)
        if interrupted:
            logging.getLogger("agentvision.startup").warning("closed %d execution(s) interrupted by a server stop", interrupted)
        yield
        await app.state.evaluations.shutdown()
        await app.state.executions.shutdown()  # running executions end as "failed", never silently
        await app.state.documents.shutdown()  # unfinished uploads are marked cancelled
        app.state.history.close()
        close = getattr(app.state.documents.store, "close", None)
        if close is not None:  # release pooled database connections on shutdown
            await asyncio.to_thread(close)

    oidc = settings.auth_mode == "oidc"
    # In oidc mode the interactive docs and the schema are not served (they map every private route for anyone).
    docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if oidc else {}
    app = FastAPI(title="AgentVision X API", version=VERSION, lifespan=lifespan, **docs)
    app.state.auth = OidcVerifier(settings) if oidc else None
    app.state.limiter = RateLimiter()
    provider_config = ProviderConfigStore(settings.provider_config_path)
    registry = ProviderRegistry(settings, provider_config)
    app.state.provider_config = provider_config
    privacy = PrivacyService(settings, shared_detector(settings.privacy_min_score))
    app.state.registry = registry
    app.state.privacy = privacy
    app.state.optimizer = OptimizerService(settings, privacy)
    app.state.router = ModelRouter(settings, registry, config=provider_config)
    app.state.usage = UsageStore(settings.usage_db_path)
    app.state.router.recorder = app.state.usage.record_call
    app.state.response_privacy = ResponsePrivacyService(settings, privacy.detector)
    app.state.chat_service = ChatService(settings, app.state.router, privacy, app.state.response_privacy)
    app.state.settings = settings
    dsn = settings.database_url.get_secret_value() if settings.database_url else None
    app.state.documents = DocumentService(
        settings, privacy, app.state.router, app.state.response_privacy,
        PostgresDocumentStore(dsn or None), GeminiEmbeddingProvider(settings),
    )
    app.state.research = ResearchService(
        settings, privacy, app.state.router, app.state.response_privacy, TavilyClient(settings)
    )
    app.state.orchestrator = Orchestrator(
        settings, app.state.router, privacy, app.state.response_privacy, app.state.research.search
    )
    app.state.orchestrator.documents = app.state.documents
    app.state.orchestrator.config = app.state.provider_config
    app.state.history = HistoryStore(settings.history_db_path, settings.history_retention_days, settings.history_enabled)
    app.state.executions = ExecutionService(
        settings, app.state.chat_service, app.state.research, orchestrator=app.state.orchestrator,
        usage=app.state.usage, history=app.state.history,
    )
    app.state.evaluations = EvaluationService(app.state)

    if settings.allowed_host_list:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_host_list)

    # CORS only matters for browsers (native apps ignore it) and is not an access control. In oidc mode only the headers
    # the API needs are allowed; the development mode keeps the earlier permissive setting for X-Document-Scope.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"] if oidc else ["*"],
        expose_headers=["X-Request-ID"],
    )

    def _ip_limited(request: Request) -> int | None:
        ip = client_ip(request)
        limiter: RateLimiter = app.state.limiter
        retry = limiter.hit(f"ip:{ip}", settings.rate_limit_ip_per_minute)
        if is_expensive(request.url.path, request.method):
            retry = limiter.hit(f"ipx:{ip}", settings.rate_limit_ip_expensive_per_minute) or retry
        return retry

    http_log = logging.getLogger("agentvision.http")  # path and sizes only: never headers, bodies or file names

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        length = request.headers.get("content-length")
        # Uploads have their own (larger) limit; everything else keeps MAX_REQUEST_BYTES.
        is_upload = request.method == "POST" and request.url.path == "/api/documents"
        limit = settings.document_max_upload_bytes + 64 * 1024 if is_upload else settings.max_request_bytes
        if is_upload and not (length and length.isdigit()):
            # Checked BEFORE the multipart body is parsed, so an unbounded chunked upload is never spooled.
            http_log.info("request rejected request_id=%s code=length_required method=%s path=%s", request_id, request.method, request.url.path)
            response = JSONResponse(
                {"error": {"code": "length_required", "message": "Uploads must declare their size (Content-Length).", "request_id": request_id}},
                status_code=411,
            )
        elif length and length.isdigit() and int(length) > limit:
            http_log.info(
                "request rejected request_id=%s code=payload_too_large method=%s path=%s declared_bytes=%s limit_bytes=%d",
                request_id, request.method, request.url.path, length, limit,
            )
            response = JSONResponse(
                {"error": {"code": "payload_too_large", "message": "Request body is too large.", "request_id": request_id}},
                status_code=413,
            )
        elif settings.rate_limit_enabled and request.method != "OPTIONS" and request.url.path not in EXEMPT_PATHS and (
            retry := _ip_limited(request)
        ):
            http_log.info("request rejected request_id=%s code=rate_limited scope=ip path=%s", request_id, request.url.path)
            response = rate_limited_response(request_id, retry)
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        if settings.environment == "production":
            response.headers["Strict-Transport-Security"] = HSTS
        return response

    register_error_handlers(app)
    app.include_router(public_router)
    app.include_router(router)
    app.include_router(ws_router)
    return app


app = create_app()
