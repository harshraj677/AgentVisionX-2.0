"""Phase 4.2b: authentication modes, the route guard and the core OIDC behaviour. Offline: locally generated RSA keys and a
fake JWKS endpoint (tests/auth_fakes.py); no Auth0 tenant, no network, no real provider calls. The full token, isolation
and log-hygiene matrix is Phase 4.2c."""
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.routes import PUBLIC_PATHS, public_router, router
from app.auth.deps import require_user
from app.auth.oidc import OWNER_PREFIX, owner_for
from app.main import create_app
from tests.auth_fakes import AUDIENCE, ISSUER, KEY_A, FakeJwks, bearer, install_fake_jwks, oidc_settings, token
from tests.conftest import OK_RESULT, FakeProvider
from tests.doc_fakes import SCOPE_A
from tests.helpers import make_settings
from tests.test_documents_api import POLICY_TXT, build, upload


# ---- configuration -----------------------------------------------------------------------------------------------------
def test_defaults_keep_the_existing_development_behaviour():
    s = make_settings()
    assert (s.environment, s.auth_mode) == ("development", "dev_header")


def test_dev_header_mode_is_refused_outside_development():
    with pytest.raises(ValidationError, match="development-only"):
        make_settings(environment="production", auth_mode="dev_header")


@pytest.mark.parametrize("kw, message", [
    ({"auth_issuer": None}, "AUTH_ISSUER and AUTH_AUDIENCE"),
    ({"auth_audience": ""}, "AUTH_ISSUER and AUTH_AUDIENCE"),
    ({"auth_issuer": "http://tenant.example.test/"}, "https"),
    ({"auth_jwks_url": "http://tenant.example.test/jwks"}, "https"),
])
def test_oidc_mode_needs_an_https_issuer_and_an_audience(kw, message):
    with pytest.raises(ValidationError, match=message):
        oidc_settings(**kw)


def test_oidc_mode_is_allowed_in_production_and_an_empty_jwks_url_means_default():
    s = oidc_settings(environment="production", allowed_hosts="api.example.test", auth_jwks_url="")
    assert s.jwks_url == "https://tenant.example.test/.well-known/jwks.json"


# ---- route guard: every route is either explicitly public or requires require_user ---------------------------------
def _deps(dependant, out=None):
    out = set() if out is None else out
    for sub in dependant.dependencies:
        out.add(sub.call)
        _deps(sub, out)
    return out


def test_every_private_route_requires_an_authenticated_user():
    missing = [(sorted(r.methods), r.path) for r in router.routes if require_user not in _deps(r.dependant)]
    assert not missing, missing


def test_only_the_approved_endpoints_are_public():
    assert {r.path for r in public_router.routes} == PUBLIC_PATHS == {"/health", "/api/ready"}


def test_no_route_is_registered_outside_the_two_routers():
    """Fails if a route is added directly on the app (or a third router) instead of the guarded/public routers."""
    app = create_app(make_settings())
    known = {(r.path, m) for r in [*router.routes, *public_router.routes] for m in r.methods}
    served = {(path, m.upper()) for path, ops in app.openapi()["paths"].items() for m in ops}
    assert served <= known, served - known


# ---- OIDC mode: anonymous callers never reach a handler ---------------------------------------------------------------
PRIVATE_CALLS = [
    ("POST", "/api/chat", {"json": {"messages": [{"role": "user", "content": "hi"}]}}),
    ("POST", "/api/privacy/scan", {"json": {"text": "hi"}}),
    ("POST", "/api/privacy/redact", {"json": {"text": "hi"}}),
    ("POST", "/api/optimize", {"json": {"text": "hi"}}),
    ("GET", "/api/router/models", {}),
    ("POST", "/api/research", {"json": {"question": "hi"}}),
    ("POST", "/api/documents", {"files": {"file": ("a.txt", b"hello world " * 5, "text/plain")}}),
    ("GET", "/api/documents", {}),
    ("POST", "/api/documents/ask", {"json": {"question": "hi", "document_ids": ["x"]}}),
    ("GET", "/api/documents/some-id", {}),
    ("POST", "/api/documents/some-id/privacy-decision", {"json": {"decision": "redact"}}),
    ("POST", "/api/documents/some-id/reindex", {}),
    ("DELETE", "/api/documents/some-id", {}),
    ("POST", "/api/documents/some-id/cancel", {}),
    ("GET", "/api/documents/some-id/pages", {}),
    ("GET", "/api/documents/some-id/text", {}),
    ("GET", "/api/providers", {}),
    ("PUT", "/api/providers/config", {"json": {}}),
    ("POST", "/api/providers/{name}/test", {}),
    ("POST", "/api/executions", {"json": {"workflow": "chat", "chat": {"messages": [{"role": "user", "content": "hi"}]}}}),
    ("GET", "/api/executions/{execution_id}", {}),
    ("GET", "/api/executions/{execution_id}/graph", {}),
    ("GET", "/api/executions/{execution_id}/logs", {}),
    ("GET", "/api/executions/{execution_id}/metrics", {}),
    ("GET", "/api/agents", {}),
    ("GET", "/api/executions", {}),
    ("GET", "/api/usage/summary", {}),
    ("GET", "/api/usage/agents", {}),
    ("GET", "/api/usage/history", {}),
    ("GET", "/api/usage/executions", {}),
    ("GET", "/api/executions/{execution_id}/events", {}),
    ("GET", "/api/executions/{execution_id}/plan", {}),
    ("GET", "/api/executions/{execution_id}/agents", {}),
    ("GET", "/api/executions/{execution_id}/agents/{agent_id}", {}),
    ("POST", "/api/executions/{execution_id}/cancel", {}),
    ("GET", "/api/prompts", {}),
    ("POST", "/api/prompts", {"json": {"name": "n", "text": "hi"}}),
    ("POST", "/api/prompts/{prompt_id}/versions", {"json": {"text": "hi"}}),
    ("GET", "/api/prompts/{prompt_id}/runs", {}),
    ("GET", "/api/performance/agents", {}),
    ("GET", "/api/cost", {}),
    ("POST", "/api/cost/prices", {"json": {"provider": "gemini", "model": "m", "input_per_mtok": 1, "output_per_mtok": 1, "note": "n", "effective_from": "2026-01-01"}}),
    ("POST", "/api/cost/budgets", {"json": {"period": "day", "amount": 1}}),
    ("POST", "/api/evaluations/executions/{execution_id}", {"json": {}}),
    ("GET", "/api/evaluations/datasets", {}),
    ("POST", "/api/evaluations/datasets", {"json": {"name": "n", "cases": [{"question": "q"}]}}),
    ("GET", "/api/evaluations/datasets/{dataset_id}/runs", {}),
    ("POST", "/api/evaluations/datasets/{dataset_id}/runs", {"json": {"label": "l"}}),
    ("GET", "/api/evaluations/runs/{run_id}", {}),
    ("POST", "/api/evaluations/runs/{run_id}/cancel", {}),
]


def test_the_anonymous_call_list_covers_every_private_route():
    assert {(m, p.replace("some-id", "{document_id}")) for m, p, _ in PRIVATE_CALLS} == {
        (m, r.path) for r in router.routes for m in r.methods}


@pytest.fixture
def oidc_client():
    provider = FakeProvider(OK_RESULT)
    app = create_app(oidc_settings())
    app.state.registry._providers["gemini"] = provider
    fake = install_fake_jwks(app, FakeJwks(KEY_A))
    return TestClient(app, raise_server_exceptions=False), provider, fake


@pytest.mark.parametrize("method, path, kw", PRIVATE_CALLS, ids=[f"{m} {p}" for m, p, _ in PRIVATE_CALLS])
def test_private_routes_reject_anonymous_requests_before_any_handler(oidc_client, method, path, kw):
    client, provider, _ = oidc_client
    r = client.request(method, path, headers={"X-Document-Scope": SCOPE_A}, **kw)  # a scope key is NOT a credential here
    assert r.status_code == 401 and r.json()["error"]["code"] == "auth_required", r.text
    assert r.headers.get("WWW-Authenticate") == "Bearer"
    assert provider.calls == 0


def test_a_valid_token_reaches_the_handler(oidc_client):
    client, provider, _ = oidc_client
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "Explain HTTP caching briefly."}]}, headers=bearer(token()))
    assert r.status_code == 200 and provider.calls == 1


@pytest.mark.parametrize("tok, code", [
    (lambda: token(exp_in=-3600), "auth_expired"),
    (lambda: token(aud="https://other.api"), "auth_invalid"),
    (lambda: token(iss="https://evil.example.test/"), "auth_invalid"),
    (lambda: "not-a-jwt", "auth_invalid"),
])
def test_rejected_tokens_return_a_reason_code_and_never_the_token(oidc_client, tok, code):
    client, provider, _ = oidc_client
    value = tok()
    r = client.get("/api/router/models", headers=bearer(value))
    assert r.status_code == 401 and r.json()["error"]["code"] == code
    assert value not in r.text and "Bearer error" in r.headers["WWW-Authenticate"]


def test_wrong_authorization_scheme_is_invalid(oidc_client):
    client, _, _ = oidc_client
    r = client.get("/api/router/models", headers={"Authorization": f"Basic {token()}"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "auth_invalid"


# ---- OIDC mode: exposure ------------------------------------------------------------------------------------------------
def test_oidc_mode_hides_the_api_docs_and_schema(oidc_client):
    client, _, _ = oidc_client
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path


def test_oidc_mode_health_and_ready_are_minimal(oidc_client):
    client, _, _ = oidc_client
    assert client.get("/health").json() == {"status": "ok", "version": client.get("/health").json()["version"]}
    assert set(client.get("/health").json()) == {"status", "version"}
    assert set(client.get("/api/ready").json()) == {"status"}


def test_oidc_mode_cors_allows_only_the_needed_headers(oidc_client):
    client, _, _ = oidc_client
    r = client.options("/api/chat", headers={"Origin": "http://localhost:8081", "Access-Control-Request-Method": "POST",
                                              "Access-Control-Request-Headers": "x-document-scope"})
    assert r.status_code == 400  # a disallowed header is refused by the preflight
    ok = client.options("/api/chat", headers={"Origin": "http://localhost:8081", "Access-Control-Request-Method": "POST",
                                               "Access-Control-Request-Headers": "authorization,content-type"})
    assert ok.status_code == 200


def test_development_mode_is_unchanged_without_a_token():
    client = TestClient(create_app(make_settings()), raise_server_exceptions=False)
    assert {"providers", "privacy", "documents"} <= set(client.get("/health").json())
    assert client.get("/openapi.json").status_code == 200
    assert client.post("/api/privacy/scan", json={"text": "hello"}).status_code == 200


# ---- ownership --------------------------------------------------------------------------------------------------------
def test_owner_is_namespaced_and_cannot_equal_a_legacy_scope_owner():
    owner = owner_for(ISSUER, "user-a")
    assert owner.startswith(OWNER_PREFIX) and len(owner) == len(OWNER_PREFIX) + 64
    assert owner == owner_for(ISSUER, "user-a") != owner_for(ISSUER, "user-b") != owner_for("https://other/", "user-a")
    assert not all(c in "0123456789abcdef" for c in owner)  # legacy owners are pure lowercase hex


def test_documents_belong_to_the_verified_user_and_the_scope_header_is_ignored():
    client, store, embedder, provider = build(**{k: v for k, v in oidc_settings().model_dump().items() if k.startswith(("auth_", "environment"))})
    install_fake_jwks(client.app, FakeJwks(KEY_A))
    a, b = bearer(token(sub="user-a")), bearer(token(sub="user-b"))
    up = client.post("/api/documents", files={"file": ("policy.txt", POLICY_TXT.encode(), "text/plain")}, headers={**a, "X-Document-Scope": SCOPE_A})
    assert up.status_code == 201, up.text
    doc_id = up.json()["id"]
    owner = next(o for o, _ in store.docs.values())
    assert owner == owner_for(ISSUER, "user-a")                                  # not the hash of the forged scope header
    assert [d["id"] for d in client.get("/api/documents", headers=a).json()["documents"]] == [doc_id]
    assert client.get("/api/documents", headers={**b, "X-Document-Scope": SCOPE_A}).json()["documents"] == []
    assert client.get(f"/api/documents/{doc_id}", headers=b).status_code == 404
    assert client.get("/api/documents", headers={"X-Document-Scope": SCOPE_A}).status_code == 401
    assert upload(client, b"x" * 50).status_code == 401                          # the old dev upload helper sends only the scope header
