"""FastAPI dependencies for authentication and document ownership.

`require_user` guards every private route (attached to the private router in app/api/routes.py). `document_owner` gives
the owner used by every document query:
  * AUTH_MODE=oidc: the owner derived from the verified token; X-Document-Scope is ignored entirely.
  * AUTH_MODE=dev_header (development only): today's X-Document-Scope key. There is no identity, so non-document routes
    stay open, exactly as before this phase.
"""
import ipaddress
import logging
from dataclasses import dataclass

from fastapi import Depends, Request
from starlette.requests import HTTPConnection

from app.auth.oidc import AuthError
from app.core.errors import AppError
from app.core.hardening import is_expensive
from app.documents.scope import owner_scope

logger = logging.getLogger("agentvision.auth")

_MESSAGES = {
    "auth_required": (401, "Sign in to use this endpoint."),
    "auth_invalid": (401, "The sign-in token was not accepted. Sign in again."),
    "auth_expired": (401, "Your sign-in session has expired. Sign in again."),
    "auth_unavailable": (503, "Sign-in could not be verified right now. Try again shortly."),
}


@dataclass(frozen=True)
class Principal:
    mode: str  # "oidc" or "dev_header"
    owner: str | None  # verified owner (oidc); None in dev_header mode, which has no identity
    # dev_header only: set for a caller on another device, who may read only the runs started from this address.
    client: str | None = None


def _other_device(host: str | None) -> str | None:
    """The caller's address when it is not this computer. Behind uvicorn this is always an IP address."""
    try:
        address = ipaddress.ip_address(host or "")
    except ValueError:
        return None  # not an address: an in-process caller (tests)
    address = getattr(address, "ipv4_mapped", None) or address
    return None if address.is_loopback else str(address)

# Browsers cannot set headers on a WebSocket. They offer these subprotocols instead: WS_PROTOCOL (which the server
# echoes back) and "bearer.<token>" (never echoed). A handshake header is not part of the URL, so not in access logs.
WS_PROTOCOL = "agentvision.v1"
_WS_BEARER = "bearer."


def _websocket_bearer(connection: HTTPConnection) -> str | None:
    offered = connection.scope.get("subprotocols") if connection.scope["type"] == "websocket" else None
    if not offered or WS_PROTOCOL not in offered:
        return None
    return next((f"Bearer {p[len(_WS_BEARER):]}" for p in offered if p.startswith(_WS_BEARER)), None)


def _reject(request: HTTPConnection, code: str) -> AppError:
    # Reason code and request ID only: never the token, the Authorization header or any claim.
    logger.info("auth rejected request_id=%s code=%s", getattr(request.state, "request_id", None), code)
    status, message = _MESSAGES[code]
    headers = {"WWW-Authenticate": 'Bearer error="invalid_token"'} if code in ("auth_invalid", "auth_expired") else (
        {"WWW-Authenticate": "Bearer"} if code == "auth_required" else None)
    return AppError(status, code, message, headers=headers)


async def authenticate(connection: HTTPConnection) -> Principal:
    """Identity from the Authorization header, for both HTTP requests and WebSocket handshakes."""
    settings = connection.app.state.settings
    if settings.auth_mode != "oidc":
        client = None if settings.dev_lan_shared_history else _other_device(connection.client.host if connection.client else None)
        return Principal(mode="dev_header", owner=None, client=client)
    header = connection.headers.get("authorization") or _websocket_bearer(connection)
    if not header or not header.strip():
        raise _reject(connection, "auth_required")
    scheme, _, token = header.strip().partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token or " " in token:
        raise _reject(connection, "auth_invalid")
    try:
        identity = await connection.app.state.auth.verify(token)
    except AuthError as exc:
        raise _reject(connection, exc.code) from None
    return Principal(mode="oidc", owner=identity.owner)


async def require_user(request: Request) -> Principal:
    principal = await authenticate(request)
    if principal.mode != "oidc":
        return principal
    settings = request.app.state.settings
    if settings.rate_limit_enabled and is_expensive(request.url.path, request.method):
        retry = request.app.state.limiter.hit(f"user:{principal.owner}", settings.rate_limit_user_expensive_per_minute)
        if retry:
            logger.info("rate limited request_id=%s scope=user", getattr(request.state, "request_id", None))
            raise AppError(429, "rate_limited", "Too many requests. Slow down and try again shortly.", headers={"Retry-After": str(retry)})
    return principal


async def document_owner(request: Request, principal: Principal = Depends(require_user)) -> str:
    if principal.mode == "oidc":
        if not principal.owner:  # cannot happen after a successful verify; never fall through to the header path
            raise _reject(request, "auth_invalid")
        return principal.owner
    return owner_scope(request)
