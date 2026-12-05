"""Live execution events over WebSocket: /api/executions/{execution_id}/ws.

Server messages (JSON):
  {"type": "snapshot", "snapshot": ExecutionSnapshot}   first, on every (re)connection
  {"type": "event", "event": ExecutionEvent}            each later change, in `seq` order
  {"type": "heartbeat"} / {"type": "pong"}
  {"type": "error", "code": "...", "message": "..."}
Sign-in: the Authorization header, or for browsers the subprotocols described in app/auth/deps.py.
Client messages: only {"type": "ping"}. The server closes with 1000 after the terminal event.

This router is separate from the HTTP routers because FastAPI's `require_user` dependency needs a Request. The handler
authenticates itself with the same `authenticate` function (tests/test_executions_api.py checks this).
"""
import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.auth.deps import WS_PROTOCOL, authenticate
from app.core.errors import AppError
from app.executions.store import OVERFLOW
from app.schemas.execution import TERMINAL_EVENTS

ws_router = APIRouter()

HEARTBEAT_SECONDS = 15
MAX_CLIENT_MESSAGE_CHARS = 256
MAX_INVALID_MESSAGES = 5
# Application close codes (4000-4999). 1000 = finished, 1013 = try again (client fell behind).
CLOSE_BAD_MESSAGES, CLOSE_UNAUTHORIZED, CLOSE_NOT_FOUND, CLOSE_LIMITED = 4400, 4401, 4404, 4429


async def _refuse(ws: WebSocket, close_code: int, code: str, message: str) -> None:
    # Accepted first: a refusal before the handshake reaches clients as a bare network failure with no reason.
    await ws.send_json({"type": "error", "code": code, "message": message})
    await ws.close(close_code)


@ws_router.websocket("/api/executions/{execution_id}/ws")
async def execution_stream(ws: WebSocket, execution_id: str) -> None:
    await ws.accept(subprotocol=WS_PROTOCOL if WS_PROTOCOL in ws.scope.get("subprotocols", []) else None)
    settings = ws.app.state.settings
    try:
        if settings.rate_limit_enabled:
            ip = ws.client.host if ws.client else "unknown"
            if ws.app.state.limiter.hit(f"ip:{ip}", settings.rate_limit_ip_per_minute):
                return await _refuse(ws, CLOSE_LIMITED, "rate_limited", "Too many requests. Try again shortly.")
        try:
            principal = await authenticate(ws)
            record = ws.app.state.executions.store.get(execution_id, principal.owner, principal.client)
            queue = record.subscribe()
        except AppError as exc:
            close = {401: CLOSE_UNAUTHORIZED, 404: CLOSE_NOT_FOUND, 429: CLOSE_LIMITED}.get(exc.status_code, 1011)
            return await _refuse(ws, close, exc.code, exc.message)
        try:
            snapshot = record.recorder.snapshot()  # no await since subscribe(): nothing can be missed in between
            await ws.send_json({"type": "snapshot", "snapshot": snapshot.model_dump(mode="json")})
            if snapshot.status in ("completed", "failed", "cancelled"):
                return await ws.close(1000)
            await _stream(ws, queue)
        finally:
            record.unsubscribe(queue)
    except (WebSocketDisconnect, RuntimeError, OSError):
        pass  # the client went away; the execution carries on and its snapshot stays available


async def _stream(ws: WebSocket, queue: asyncio.Queue) -> None:
    receive = asyncio.create_task(ws.receive())
    next_event = asyncio.create_task(queue.get())
    invalid = 0
    try:
        while True:
            done, _ = await asyncio.wait({receive, next_event}, timeout=HEARTBEAT_SECONDS, return_when=asyncio.FIRST_COMPLETED)
            if not done:
                await ws.send_json({"type": "heartbeat"})
                continue
            if next_event in done:
                event = next_event.result()
                if event is OVERFLOW:
                    return await ws.close(1013)
                await ws.send_json({"type": "event", "event": event.model_dump(mode="json")})
                if event.event_type in TERMINAL_EVENTS:
                    return await ws.close(1000)
                next_event = asyncio.create_task(queue.get())
            if receive in done:
                message = receive.result()
                if message["type"] == "websocket.disconnect":
                    return
                if _is_ping(message.get("text")):
                    await ws.send_json({"type": "pong"})
                else:
                    invalid += 1
                    await ws.send_json({"type": "error", "code": "invalid_message", "message": 'Only {"type": "ping"} is accepted.'})
                    if invalid >= MAX_INVALID_MESSAGES:
                        return await ws.close(CLOSE_BAD_MESSAGES)
                receive = asyncio.create_task(ws.receive())
    finally:
        for task in (receive, next_event):
            task.cancel()


def _is_ping(text: str | None) -> bool:
    if not text or len(text) > MAX_CLIENT_MESSAGE_CHARS:
        return False
    try:
        value = json.loads(text)
    except ValueError:
        return False
    return isinstance(value, dict) and value.get("type") == "ping"
