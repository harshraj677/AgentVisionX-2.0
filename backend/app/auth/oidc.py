"""Verification of OIDC access tokens (Auth0) for AUTH_MODE=oidc.

Only RS256 tokens signed by a key in the issuer's published JWKS are accepted, and only after the signature, issuer,
audience, expiry and not-before checks pass. The unverified header is read solely to choose the signing key; no claim is
trusted before verification. The document owner is derived from the VERIFIED issuer and subject, never from anything the
client sends. Tokens and claims are never logged.
"""
import asyncio
import hashlib
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx
import jwt
from jwt import PyJWK

from app.core.config import Settings

logger = logging.getLogger("agentvision.auth")

ALGORITHM = "RS256"
MAX_TOKEN_CHARS = 8192  # well above a real Auth0 access token; bounds parsing work on garbage input
# Owners derived from a verified identity. Legacy (dev_header) owners are 64 lowercase hex characters (SHA-256 of the
# device key), so a value starting with "oidc:" can never equal one of them.
OWNER_PREFIX = "oidc:"


class AuthError(Exception):
    """A content-free verification failure. code: auth_invalid | auth_expired | auth_unavailable."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


JwksFetcher = Callable[[str], Awaitable[dict]]


async def fetch_jwks(url: str, timeout: float) -> dict:
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        response = await client.get(url, headers={"Accept": "application/json"})
        response.raise_for_status()
        return response.json()


def owner_for(issuer: str, subject: str) -> str:
    """Stable owner for a verified identity: same issuer + subject -> same owner, across devices and sessions."""
    return OWNER_PREFIX + hashlib.sha256(f"{issuer}\x00{subject}".encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Identity:
    owner: str


class JwksCache:
    """Signing keys by kid. Cached for `ttl` seconds; an unknown kid triggers at most one re-fetch per `min_refetch`
    seconds (key rotation without letting random kids hammer the issuer). A failed re-fetch keeps the last good keys;
    with no usable keys at all, verification fails closed (auth_unavailable)."""

    def __init__(self, url: str, fetcher: JwksFetcher, ttl: float, min_refetch: float = 30, clock: Callable[[], float] = time.monotonic):
        self._url, self._fetcher, self._ttl, self._min_refetch, self._clock = url, fetcher, ttl, min_refetch, clock
        self._keys: dict[str, PyJWK] | None = None
        self._expires = 0.0
        self._last_fetch = -float("inf")
        self._lock = asyncio.Lock()

    async def key_for(self, kid: str) -> PyJWK:
        keys = await self._load(force=False)
        if kid not in keys and self._clock() - self._last_fetch >= self._min_refetch:
            keys = await self._load(force=True)
        if kid not in keys:
            raise AuthError("auth_invalid")
        return keys[kid]

    async def _load(self, force: bool) -> dict[str, PyJWK]:
        async with self._lock:
            if not force and self._keys is not None and self._clock() < self._expires:
                return self._keys
            self._last_fetch = self._clock()
            try:
                keys = self._parse(await self._fetcher(self._url))
            except Exception as exc:
                logger.warning("jwks fetch failed: %s", type(exc).__name__)
                keys = {}
            if keys:
                self._keys, self._expires = keys, self._clock() + self._ttl
            elif self._keys is None:
                raise AuthError("auth_unavailable")
            return self._keys

    @staticmethod
    def _parse(data: object) -> dict[str, PyJWK]:
        keys: dict[str, PyJWK] = {}
        entries = data.get("keys") if isinstance(data, dict) else None
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            kid = entry.get("kid")
            if (not isinstance(kid, str) or not kid or entry.get("kty") != "RSA" or entry.get("use", "sig") != "sig"
                    or entry.get("alg", ALGORITHM) != ALGORITHM):
                continue
            try:
                keys[kid] = PyJWK(entry, algorithm=ALGORITHM)
            except Exception:  # malformed key material: skip it, never trust it
                continue
        return keys


class OidcVerifier:
    def __init__(self, settings: Settings, fetcher: JwksFetcher | None = None, clock: Callable[[], float] = time.monotonic):
        self._issuer = settings.auth_issuer or ""
        self._audience = settings.auth_audience or ""
        self._leeway = settings.auth_leeway_seconds
        timeout = settings.auth_jwks_timeout_seconds
        self._jwks = JwksCache(
            settings.jwks_url, fetcher or (lambda url: fetch_jwks(url, timeout)), settings.auth_jwks_cache_seconds, clock=clock
        )

    async def verify(self, token: str) -> Identity:
        if not token or len(token) > MAX_TOKEN_CHARS:
            raise AuthError("auth_invalid")
        try:
            header = jwt.get_unverified_header(token)  # only to select the key; nothing in it is trusted
        except jwt.InvalidTokenError:
            raise AuthError("auth_invalid") from None
        kid = header.get("kid")
        if header.get("alg") != ALGORITHM or not isinstance(kid, str) or not kid:
            raise AuthError("auth_invalid")
        key = await self._jwks.key_for(kid)
        try:
            claims = jwt.decode(
                token, key=key.key, algorithms=[ALGORITHM], audience=self._audience, issuer=self._issuer,
                leeway=self._leeway, options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.ExpiredSignatureError:
            raise AuthError("auth_expired") from None
        except jwt.InvalidTokenError:
            raise AuthError("auth_invalid") from None
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject.strip():
            raise AuthError("auth_invalid")
        return Identity(owner=owner_for(self._issuer, subject))
