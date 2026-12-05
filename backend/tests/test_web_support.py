"""What the web app added to the backend: browser WebSocket sign-in, the execution list and the local web origin."""
import pytest
from starlette.websockets import WebSocketDisconnect

from app.auth.deps import WS_PROTOCOL
from tests.agent_fakes import AgentProvider
from tests.auth_fakes import KEY_A, FakeJwks, bearer, install_fake_jwks, oidc_settings, token
from tests.helpers import make_settings
from tests.test_agents_api import body, start_client, wait  # noqa: F401  (start_client is a fixture)
from tests.test_executions_api import drain, start
from tests.test_usage import chat


@pytest.fixture
def signed_in(start_client):
    settings = {k: v for k, v in oidc_settings().model_dump().items() if k.startswith(("auth_", "environment"))}
    client = start_client(AgentProvider(), **settings)
    install_fake_jwks(client.app, FakeJwks(KEY_A))
    return client


def socket(client, execution_id, protocols):
    return client.websocket_connect(f"/api/executions/{execution_id}/ws", subprotocols=protocols)


def test_a_browser_can_sign_in_to_the_socket_and_only_the_protocol_name_is_echoed(signed_in):
    mine = token(sub="user-a")
    s = chat(signed_in, headers=bearer(mine))
    with socket(signed_in, s["execution_id"], [WS_PROTOCOL, f"bearer.{mine}"]) as ws:
        assert ws.accepted_subprotocol == WS_PROTOCOL
        messages, code = drain(ws)
    assert messages[0]["type"] == "snapshot" and code == 1000


@pytest.mark.parametrize("protocols, close_code", [
    (lambda: [], 4401),
    (lambda: [WS_PROTOCOL], 4401),
    (lambda: [f"bearer.{token(sub='user-a')}"], 4401),  # without the protocol name the token is not read
    (lambda: [WS_PROTOCOL, "bearer.not-a-jwt"], 4401),
    (lambda: [WS_PROTOCOL, f"bearer.{token(sub='user-b')}"], 4404),  # someone else's execution
])
def test_socket_refuses_missing_bad_or_other_users_tokens(signed_in, protocols, close_code):
    s = chat(signed_in, headers=bearer(token(sub="user-a")))
    with socket(signed_in, s["execution_id"], protocols()) as ws:
        messages, code = drain(ws)
    assert code == close_code and [m["type"] for m in messages] == ["error"]


def test_the_subprotocol_token_is_not_accepted_on_http_routes(signed_in):
    r = signed_in.get("/api/executions", headers={"Sec-WebSocket-Protocol": f"{WS_PROTOCOL}, bearer.{token()}"})
    assert r.status_code == 401


def test_each_user_lists_only_their_own_executions(signed_in):
    a, b = bearer(token(sub="user-a")), bearer(token(sub="user-b"))
    first = chat(signed_in, "What is HTTPS?", headers=a)
    second = chat(signed_in, "What is TLS?", headers=a)
    mine = signed_in.get("/api/executions", headers=a).json()
    assert [e["execution_id"] for e in mine["executions"]] == [second["execution_id"], first["execution_id"]]
    row = mine["executions"][0]
    assert row["status"] == "completed" and row["query"] == "What is TLS?" and row["agents"] and row["usage"]
    assert row["error"] is None and mine["ttl_seconds"] > 0
    assert signed_in.get("/api/executions", headers=b).json()["executions"] == []


def test_the_local_web_origin_is_allowed_by_default():
    assert "http://localhost:3000" in make_settings().cors_origin_list
