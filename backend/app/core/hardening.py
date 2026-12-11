"""Rate limiting and response security headers.

The limiter is in-process (one container, one worker; see docs/DEPLOYMENT.md). It is a fixed-window counter keyed by
client IP (and by verified user for private routes), kept in memory only: nothing is logged except the bucket name and
request ID, never tokens or content. Behind Caddy the real client IP arrives through uvicorn's --proxy-headers.
"""
import logging
import time

from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("agentvision.ratelimit")

# Routes that spend provider money or CPU get the tighter budget.
EXPENSIVE_PREFIXES = ("/api/chat", "/api/research", "/api/documents", "/api/optimize", "/api/privacy")
EXEMPT_PATHS = frozenset({"/health", "/api/ready"})  # load-balancer / uptime probes
_MAX_BUCKETS = 50_000


class RateLimiter:
    def __init__(self, window_seconds: int = 60) -> None:
        self.window = window_seconds
        self._buckets: dict[str, tuple[float, int]] = {}

    def hit(self, key: str, limit: int, now: float | None = None) -> int | None:
        """Count one request. Returns None when allowed, else the seconds until the window resets."""
        now = time.monotonic() if now is None else now
        if len(self._buckets) > _MAX_BUCKETS:  # bound memory under a flood of distinct keys
            self._buckets = {k: v for k, v in self._buckets.items() if now - v[0] < self.window}
            if len(self._buckets) > _MAX_BUCKETS:
                self._buckets.clear()
        start, count = self._buckets.get(key, (now, 0))
        if now - start >= self.window:
            start, count = now, 0
        count += 1
        self._buckets[key] = (start, count)
        if count > limit:
            return max(1, int(self.window - (now - start)) + 1)
        return None


def is_expensive(path: str, method: str = "POST") -> bool:
    # Only STARTING an execution (POST on the exact collection path) spends money; listing and snapshot polling must not
    # use that budget.
    if path == "/api/executions":
        return method == "POST"
    if path.startswith("/api/evaluations/") and path.endswith("/runs"):
        return method == "POST"  # starts a batch of paid runs
    if path.startswith("/api/evaluations/executions/"):
        return method == "POST"  # may ask a model to judge the answer
    if path.startswith("/api/providers/") and path.endswith("/test"):
        return method == "POST"  # one real call to the provider
    if path == "/api/documents" or path.startswith("/api/documents/"):
        return method != "GET"  # reading status and extracted text costs nothing; processing is polled while it runs
    return path.startswith(EXPENSIVE_PREFIXES)


def rate_limited_response(request_id: str | None, retry_after: int) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": "rate_limited", "message": "Too many requests. Slow down and try again shortly.", "request_id": request_id}},
        status_code=429,
        headers={"Retry-After": str(retry_after)},
    )


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}
HSTS = "max-age=31536000; includeSubDomains"
