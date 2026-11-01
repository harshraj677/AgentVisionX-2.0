"""Production hardening: rate limits, security headers, trusted hosts, production config. Offline, fake tokens/JWKS."""
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.hardening import RateLimiter
from app.main import create_app
from tests.auth_fakes import FakeJwks, KEY_A, bearer, install_fake_jwks, oidc_settings, token
from tests.helpers import make_settings


def client_for(settings, **kw):
    return TestClient(create_app(settings), raise_server_exceptions=False, **kw)


# ---- limiter unit -------------------------------------------------------------------------------------------------------
def test_limiter_blocks_after_limit_and_resets_after_window():
    lim = RateLimiter(window_seconds=60)
    assert [lim.hit("k", 3, now=0) for _ in range(3)] == [None, None, None]
    retry = lim.hit("k", 3, now=10)
    assert retry is not None and 1 <= retry <= 60
    assert lim.hit("other", 3, now=10) is None  # keys are independent
    assert lim.hit("k", 3, now=61) is None  # new window


# ---- IP limits ----------------------------------------------------------------------------------------------------------
def test_ip_limit_returns_429_with_retry_after_and_request_id():
    c = client_for(make_settings(rate_limit_enabled=True, rate_limit_ip_per_minute=5, rate_limit_ip_expensive_per_minute=100))
    codes = [c.get("/api/router/models").status_code for _ in range(8)]
    assert 429 in codes and codes[:5] == [codes[0]] * 5
    r = c.get("/api/router/models")
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 1
    assert r.json()["error"]["code"] == "rate_limited" and r.json()["error"]["request_id"]


def test_expensive_routes_have_a_tighter_ip_limit():
    c = client_for(make_settings(rate_limit_enabled=True, rate_limit_ip_expensive_per_minute=3))
    codes = [c.post("/api/privacy/scan", json={"text": "hello"}).status_code for _ in range(6)]
    assert codes[3:] == [429, 429, 429]


def test_health_and_ready_are_exempt_from_rate_limits():
    c = client_for(make_settings(rate_limit_enabled=True, rate_limit_ip_per_minute=2))
    assert all(c.get("/health").status_code == 200 for _ in range(10))


def test_rate_limiting_can_be_disabled():
    c = client_for(make_settings(rate_limit_enabled=False, rate_limit_ip_per_minute=1))
    assert all(c.get("/api/router/models").status_code != 429 for _ in range(5))


# ---- per-user limit (oidc) ----------------------------------------------------------------------------------------------
def test_user_limit_is_per_identity_not_shared():
    app = create_app(oidc_settings(rate_limit_enabled=True, rate_limit_user_expensive_per_minute=2, rate_limit_ip_expensive_per_minute=1000))
    install_fake_jwks(app, FakeJwks(KEY_A))
    c = TestClient(app, raise_server_exceptions=False)
    a, b = bearer(token(sub="user-a")), bearer(token(sub="user-b"))
    statuses_a = [c.post("/api/privacy/scan", json={"text": "hi"}, headers=a).status_code for _ in range(4)]
    assert statuses_a[2:] == [429, 429]
    assert c.post("/api/privacy/scan", json={"text": "hi"}, headers=b).status_code != 429


def test_unauthenticated_requests_do_not_consume_a_users_budget():
    app = create_app(oidc_settings(rate_limit_enabled=True, rate_limit_user_expensive_per_minute=2, rate_limit_ip_expensive_per_minute=1000))
    c = TestClient(app, raise_server_exceptions=False)
    assert [c.post("/api/privacy/scan", json={"text": "hi"}).status_code for _ in range(4)] == [401] * 4


# ---- security headers ---------------------------------------------------------------------------------------------------
def test_security_headers_on_every_response_including_errors():
    c = client_for(make_settings())
    for r in (c.get("/health"), c.get("/nope"), c.post("/api/chat", json={})):
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.headers["X-Frame-Options"] == "DENY"
        assert r.headers["Referrer-Policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
        assert r.headers["Cache-Control"] == "no-store"


def test_hsts_only_in_production():
    assert "Strict-Transport-Security" not in client_for(make_settings()).get("/health").headers
    prod = oidc_settings(environment="production", allowed_hosts="testserver")
    assert "max-age" in client_for(prod).get("/health").headers["Strict-Transport-Security"]


# ---- trusted hosts / production config ----------------------------------------------------------------------------------
def test_unknown_host_header_is_rejected():
    c = client_for(oidc_settings(environment="production", allowed_hosts="api.example.test"))
    assert c.get("/health", headers={"Host": "evil.test"}).status_code == 400
    assert c.get("/health", headers={"Host": "api.example.test"}).status_code == 200


def test_production_requires_allowed_hosts():
    with pytest.raises(ValidationError, match="ALLOWED_HOSTS"):
        oidc_settings(environment="production")


def test_production_hides_api_docs_and_schema_and_health_details():
    c = client_for(oidc_settings(environment="production", allowed_hosts="testserver"))
    assert [c.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")] == [404] * 3
    assert c.get("/health").json() == {"status": "ok", "version": c.get("/health").json()["version"]}


def test_internal_errors_do_not_leak_details():
    app = create_app(oidc_settings())

    @app.get("/boom-test")
    async def boom():
        raise RuntimeError("secret-internal-detail postgres://user:pw@host")

    r = TestClient(app, raise_server_exceptions=False).get("/boom-test")
    assert r.status_code in (401, 404, 500)
    assert "secret-internal-detail" not in r.text and "postgres://" not in r.text
