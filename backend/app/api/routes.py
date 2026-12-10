from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from app.agents.registry import AGENTS
from app.api.cost import ROUTES as COST_ROUTES
from app.api.evaluations import ROUTES as EVALUATION_ROUTES
from app.api.performance import ROUTES as PERFORMANCE_ROUTES
from app.api.playground import ROUTES as PLAYGROUND_ROUTES
from app.api.providers import ROUTES as PROVIDER_ROUTES
from app.api.usage import ROUTES as USAGE_ROUTES
from app.usage.context import UsageScope, usage_scope
from app.auth.deps import Principal, document_owner, require_user
from app.documents.scope import owner_scope
from app.core.errors import AppError

from app.schemas.chat import ChatRequest, ChatResponse, DocumentsHealth, HealthResponse, ReadyResponse
from app.schemas.agents import AgentInfo, AgentRegistryOut
from app.schemas.execution import (
    ExecutionList, ExecutionStatus, ExecutionSummary, NodeError, WorkflowName,
    AgentDetail, ExecutionAgents, ExecutionEvents, ExecutionGraph, ExecutionLogs, ExecutionPlanOut, ExecutionRequest,
    ExecutionSnapshot, GraphNodeStatus,
)
from app.schemas.documents import (
    AskRequest, AskResponse, DocumentList, DocumentOut, DocumentPages, DocumentText, PrivacyDecisionRequest,
)
from app.schemas.research import ResearchRequest, ResearchResponse, ResearchStatus
from app.schemas.routing import RouterModelsResponse
from app.schemas.optimize import OptimizeRequest, OptimizeResponse
from app.schemas.privacy import (
    PrivacyRedactRequest,
    PrivacyRedactResponse,
    PrivacyScanRequest,
    PrivacyScanResponse,
    PrivacyStatus,
)
from app.services.chat_service import ChatService
from app.services.optimizer_service import OptimizerService
from app.services.privacy_service import PrivacyService

# Public: only these two, and in AUTH_MODE=oidc they return status (and version) only. Everything else is on `router`,
# which requires an authenticated user for EVERY route it holds (tests/test_auth.py fails if a route escapes it).
public_router = APIRouter()
router = APIRouter(dependencies=[Depends(require_user)])
PUBLIC_PATHS = frozenset({"/health", "/api/ready"})
VERSION = "0.7.0"


def get_chat_service(request: Request) -> ChatService:
    return request.app.state.chat_service


def get_privacy_service(request: Request) -> PrivacyService:
    return request.app.state.privacy


def get_optimizer_service(request: Request) -> OptimizerService:
    return request.app.state.optimizer


def _minimal(request: Request) -> bool:
    return request.app.state.settings.auth_mode == "oidc"


@public_router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    if _minimal(request):  # no provider, model or database details for unauthenticated callers
        return JSONResponse({"status": "ok", "version": VERSION})  # type: ignore[return-value]
    return HealthResponse(
        version=VERSION,
        providers=request.app.state.registry.configured_status(),
        privacy=PrivacyStatus(
            ready=request.app.state.privacy.detector.ready,
            response_policy=request.app.state.response_privacy.policy.mode,
        ),
        research=ResearchStatus(configured=request.app.state.research.search.is_configured()),
        documents=DocumentsHealth(
            database_configured=request.app.state.documents.store.is_configured(),
            embedding_configured=request.app.state.documents.embedder.is_configured(),
            embedding_model=request.app.state.documents.embedder.model,
            embedding_dimensions=request.app.state.documents.embedder.dimensions,
        ),
    )


@public_router.get("/api/ready", response_model=ReadyResponse)
async def ready(request: Request) -> ReadyResponse:
    """Readiness: is the document database actually reachable? Never calls an AI provider and exposes no details."""
    database = await request.app.state.documents.readiness()
    status = "ok" if database in ("ok", "not_configured") else "degraded"
    if _minimal(request):  # the specific database state is a diagnostic, not for anonymous callers
        return JSONResponse({"status": status})  # type: ignore[return-value]
    return ReadyResponse(status=status, database=database)


@router.post("/api/chat", response_model=ChatResponse)
async def chat(
    req: ChatRequest, request: Request, service: ChatService = Depends(get_chat_service),
    principal: Principal = Depends(require_user),
) -> ChatResponse:
    usage_scope.set(UsageScope(principal.owner or "", workflow="chat"))
    return await service.chat(req, request.state.request_id)


@router.post("/api/privacy/scan", response_model=PrivacyScanResponse)
async def privacy_scan(
    req: PrivacyScanRequest, request: Request, service: PrivacyService = Depends(get_privacy_service)
) -> PrivacyScanResponse:
    return await service.scan(req.text, request.state.request_id)


@router.post("/api/privacy/redact", response_model=PrivacyRedactResponse)
async def privacy_redact(
    req: PrivacyRedactRequest, request: Request, service: PrivacyService = Depends(get_privacy_service)
) -> PrivacyRedactResponse:
    return await service.redact(req.text, request.state.request_id)


@router.post("/api/optimize", response_model=OptimizeResponse)
async def optimize(
    req: OptimizeRequest, request: Request, service: OptimizerService = Depends(get_optimizer_service)
) -> OptimizeResponse:
    """Local, deterministic suggestion only. Calls no AI provider and sends nothing anywhere."""
    return await service.optimize(req.text, request.state.request_id)


@router.get("/api/router/models", response_model=RouterModelsResponse)
async def router_models(request: Request) -> RouterModelsResponse:
    """Configured models, their availability, and any price/latency data that is actually known (else null)."""
    return request.app.state.router.snapshot()


@router.post("/api/research", response_model=ResearchResponse)
async def research(
    req: ResearchRequest, request: Request, principal: Principal = Depends(require_user)
) -> ResearchResponse:
    """Privacy-checked question -> one Tavily search -> bounded, cited synthesis -> response privacy scan."""
    usage_scope.set(UsageScope(principal.owner or "", workflow="research"))
    return await request.app.state.research.research(req, request.state.request_id)


# ---- execution graph. The live stream for these is the WebSocket in app/api/executions.py. In AUTH_MODE=oidc an
# execution is visible only to the user who started it; in dev_header mode its unguessable ID is the only protection. ----

def _execution(request: Request, execution_id: str, principal: Principal) -> ExecutionSnapshot:
    return request.app.state.executions.store.get(execution_id, principal.owner, principal.client).recorder.snapshot()


@router.post("/api/executions", response_model=ExecutionSnapshot, status_code=202)
async def start_execution(
    req: ExecutionRequest, request: Request, principal: Principal = Depends(require_user)
) -> ExecutionSnapshot:
    """Starts the chat, research or multi-agent workflow in the background. Follow it over the WebSocket or by polling the snapshot.
    Pipeline failures (privacy, routing, provider ...) are reported in the snapshot, not as an HTTP error here."""
    # Documents are authorised exactly as on /api/documents: the verified user, or the X-Document-Scope key.
    documents_owner = None
    if req.workflow == "agents" and req.agents.document_ids:
        documents_owner = principal.owner if principal.mode == "oidc" else owner_scope(request)
    return request.app.state.executions.start(
        req, principal.owner, request.state.request_id, client=principal.client, documents_owner=documents_owner)


def _summary(s: ExecutionSnapshot, source: str) -> ExecutionSummary:
    orchestration = s.orchestration or {}
    return ExecutionSummary(
        execution_id=s.execution_id, workflow=s.workflow, query=s.query, status=s.status, created_at=s.created_at,
        duration_ms=s.duration_ms, agents=orchestration.get("selected_agents") or [],
        category=(orchestration.get("routing") or {}).get("task_category"), usage=s.usage,
        error=NodeError(code=s.error.code, message=s.error.message) if s.error else None, source=source,
    )


@router.get("/api/executions", response_model=ExecutionList)
async def list_executions(
    request: Request, principal: Principal = Depends(require_user),
    limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0),
    workflow: WorkflowName | None = None, status: ExecutionStatus | None = None,
    since: datetime | None = None, until: datetime | None = None,
) -> ExecutionList:
    """The caller's executions, newest first, with paging and filters. In dev_header mode there is no identity: this
    computer sees all; another device sees only the runs it started (unless DEV_LAN_SHARED_HISTORY)."""
    settings = request.app.state.settings
    history = request.app.state.history
    if history.available:
        def iso(moment: datetime | None) -> str | None:  # a time without a zone is UTC
            if moment is None:
                return None
            moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
            return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

        rows, total = history.list(principal.owner, limit=limit, offset=offset, workflow=workflow, status=status,
                                   since=iso(since), until=iso(until), client=principal.client)
        return ExecutionList(executions=[_summary(s, source) for s, source in rows], total=total, persisted=True,
                             retention_days=history.retention_days, ttl_seconds=settings.execution_ttl_seconds)
    found = [_summary(r.recorder.state, "api") for r in request.app.state.executions.store.list(principal.owner, principal.client)
             if (not workflow or r.recorder.state.workflow == workflow)
             and (not status or r.recorder.state.status == status)]
    return ExecutionList(executions=found[offset:offset + limit], total=len(found),
                         ttl_seconds=settings.execution_ttl_seconds)


@router.get("/api/executions/{execution_id}", response_model=ExecutionSnapshot)
async def get_execution(
    execution_id: str, request: Request, principal: Principal = Depends(require_user)
) -> ExecutionSnapshot:
    return _execution(request, execution_id, principal)


@router.get("/api/executions/{execution_id}/graph", response_model=ExecutionGraph)
async def get_execution_graph(
    execution_id: str, request: Request, principal: Principal = Depends(require_user)
) -> ExecutionGraph:
    s = _execution(request, execution_id, principal)
    return ExecutionGraph(
        execution_id=s.execution_id, workflow=s.workflow, status=s.status, current_node_id=s.current_node_id,
        nodes=[GraphNodeStatus(id=n.id, name=n.name, type=n.type, status=n.status, agent_id=n.agent_id,
                               depends_on=n.depends_on) for n in s.nodes],
        edges=s.edges, unavailable_stages=s.unavailable_stages, last_seq=s.last_seq,
    )


@router.get("/api/executions/{execution_id}/logs", response_model=ExecutionLogs)
async def get_execution_logs(
    execution_id: str, request: Request, principal: Principal = Depends(require_user)
) -> ExecutionLogs:
    s = _execution(request, execution_id, principal)
    return ExecutionLogs(execution_id=s.execution_id, logs=s.logs)


def _agent_info(request: Request, spec) -> AgentInfo:
    """Which provider and models the agent would really use now. "Enabled" follows configuration; there is no switch."""
    if spec.id == "search":
        ok = request.app.state.orchestrator.search.is_configured()
        provider, models, reason = "tavily", [], None if ok else "TAVILY_API_KEY is not set on the server"
    else:
        eligible = request.app.state.router.eligible()
        ok = bool(eligible)
        provider = eligible[0].provider if eligible else None
        models = [c.model for c in eligible]
        reason = None if ok else "No AI model is configured or available"
    return AgentInfo(id=spec.id, name=spec.name, purpose=spec.purpose, description=spec.description,
                     provider=provider, models=models, enabled=ok, disabled_reason=reason)


@router.get("/api/agents", response_model=AgentRegistryOut)
async def list_agents(request: Request) -> AgentRegistryOut:
    """The fixed agent registry."""
    return AgentRegistryOut(agents=[_agent_info(request, a) for a in AGENTS.values()])


@router.get("/api/executions/{execution_id}/events", response_model=ExecutionEvents)
async def get_execution_events(
    execution_id: str, request: Request, after: int = 0, principal: Principal = Depends(require_user)
) -> ExecutionEvents:
    record = request.app.state.executions.store.get(execution_id, principal.owner, principal.client)
    return ExecutionEvents(execution_id=execution_id, events=[e for e in record.events if e.seq > after],
                           last_seq=record.recorder.state.last_seq)


@router.get("/api/executions/{execution_id}/plan", response_model=ExecutionPlanOut)
async def get_execution_plan(
    execution_id: str, request: Request, principal: Principal = Depends(require_user)
) -> ExecutionPlanOut:
    """Routing decision and orchestration plan (null for Chat/Research, or before routing has finished)."""
    s = _execution(request, execution_id, principal)
    return ExecutionPlanOut(execution_id=s.execution_id, orchestration=s.orchestration)


def _agent_detail(s: ExecutionSnapshot, agent_id: str) -> AgentDetail:
    spec = AGENTS[agent_id]
    nodes = [n for n in s.nodes if n.agent_id == agent_id]
    ids = {n.id for n in nodes}
    return AgentDetail(execution_id=s.execution_id, agent_id=spec.id, name=spec.name, purpose=spec.purpose,
                       selected=bool(nodes), nodes=nodes, logs=[entry for entry in s.logs if entry.node_id in ids])


@router.get("/api/executions/{execution_id}/agents", response_model=ExecutionAgents)
async def get_execution_agents(
    execution_id: str, request: Request, principal: Principal = Depends(require_user)
) -> ExecutionAgents:
    s = _execution(request, execution_id, principal)
    selected = dict.fromkeys(n.agent_id for n in s.nodes if n.agent_id)
    return ExecutionAgents(execution_id=s.execution_id, agents=[_agent_detail(s, a) for a in selected])


@router.get("/api/executions/{execution_id}/agents/{agent_id}", response_model=AgentDetail)
async def get_execution_agent(
    execution_id: str, agent_id: str, request: Request, principal: Principal = Depends(require_user)
) -> AgentDetail:
    """One agent's inputs, outputs, metrics and logs."""
    s = _execution(request, execution_id, principal)
    if agent_id not in AGENTS:
        raise AppError(404, "agent_not_found", "There is no such agent.")
    return _agent_detail(s, agent_id)


@router.post("/api/executions/{execution_id}/cancel", response_model=ExecutionSnapshot)
async def cancel_execution(
    execution_id: str, request: Request, principal: Principal = Depends(require_user)
) -> ExecutionSnapshot:
    return request.app.state.executions.cancel(execution_id, principal.owner, request.state.request_id, principal.client)


# ---- documents (Phase 7). Every route is scoped by `document_owner` (the verified user in AUTH_MODE=oidc, the
# X-Document-Scope key in development dev_header mode); IDs alone never grant access. ----

@router.post("/api/documents", response_model=DocumentOut, status_code=201)
async def upload_document(
    request: Request, file: UploadFile = File(...), owner: str = Depends(document_owner),
    background: bool = Query(False, description="Answer at once and process in the background; poll the document."),
) -> DocumentOut:
    limit = request.app.state.settings.document_max_upload_bytes
    data = await file.read(limit + 1)  # never read more than the limit allows
    if len(data) > limit:
        raise AppError(413, "document_too_large", f"Files are limited to {limit // (1024 * 1024)} MB.")
    return await request.app.state.documents.upload(owner, file.filename, data, request.state.request_id, background)


@router.post("/api/documents/{document_id}/cancel", response_model=DocumentOut)
async def cancel_document(document_id: str, request: Request, owner: str = Depends(document_owner)) -> DocumentOut:
    return await request.app.state.documents.cancel(owner, document_id, request.state.request_id)


@router.get("/api/documents/{document_id}/pages", response_model=DocumentPages)
async def document_pages(
    document_id: str, request: Request, owner: str = Depends(document_owner),
    offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
) -> DocumentPages:
    """Page-by-page extraction results: text, how each page was read, and which pages failed."""
    return await request.app.state.documents.pages(owner, document_id, offset, limit)


@router.get("/api/documents/{document_id}/text", response_model=DocumentText)
async def document_text(document_id: str, request: Request, owner: str = Depends(document_owner)) -> DocumentText:
    filename, text = await request.app.state.documents.text(owner, document_id)
    return DocumentText(document_id=document_id, filename=filename, text=text)


@router.get("/api/documents", response_model=DocumentList)
async def list_documents(request: Request, owner: str = Depends(document_owner)) -> DocumentList:
    return DocumentList(documents=await request.app.state.documents.list(owner))


@router.post("/api/documents/ask", response_model=AskResponse)
async def ask_documents(
    req: AskRequest, request: Request, owner: str = Depends(document_owner),
    principal: Principal = Depends(require_user),
) -> AskResponse:
    usage_scope.set(UsageScope(principal.owner or "", workflow="documents"))
    return await request.app.state.documents.ask(owner, req, request.state.request_id)


@router.get("/api/documents/{document_id}", response_model=DocumentOut)
async def get_document(document_id: str, request: Request, owner: str = Depends(document_owner)) -> DocumentOut:
    return await request.app.state.documents.get(owner, document_id)


@router.post("/api/documents/{document_id}/privacy-decision", response_model=DocumentOut)
async def document_privacy_decision(
    document_id: str, req: PrivacyDecisionRequest, request: Request, owner: str = Depends(document_owner)
) -> DocumentOut:
    return await request.app.state.documents.decide(owner, document_id, req.decision, request.state.request_id)


@router.post("/api/documents/{document_id}/reindex", response_model=DocumentOut)
async def reindex_document(document_id: str, request: Request, owner: str = Depends(document_owner)) -> DocumentOut:
    return await request.app.state.documents.reindex(owner, document_id, request.state.request_id)


@router.delete("/api/documents/{document_id}", status_code=204)
async def delete_document(document_id: str, request: Request, owner: str = Depends(document_owner)) -> Response:
    await request.app.state.documents.delete(owner, document_id, request.state.request_id)
    return Response(status_code=204)


for _path, _handler, _model in USAGE_ROUTES:  # on the guarded router itself, not a nested one
    router.add_api_route(_path, _handler, methods=["GET"], response_model=_model)
for _method, _path, _handler, _model, _status in (*PLAYGROUND_ROUTES, *PERFORMANCE_ROUTES, *COST_ROUTES, *EVALUATION_ROUTES,
                                                  *PROVIDER_ROUTES):
    router.add_api_route(_path, _handler, methods=[_method], response_model=_model, status_code=_status)
