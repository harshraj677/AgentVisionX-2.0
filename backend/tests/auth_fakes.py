"""Offline OIDC test helpers: locally generated RSA keys, a fake JWKS endpoint and a token factory. No real tenant, no
network. All identities are synthetic."""
import time

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from app.auth.oidc import OidcVerifier
from tests.helpers import make_settings

ISSUER = "https://tenant.example.test/"
AUDIENCE = "https://api.agentvision.test"


class KeyPair:
    def __init__(self, kid: str):
        self.kid = kid
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.jwk = {**RSAAlgorithm.to_jwk(self.private.public_key(), as_dict=True), "kid": kid, "use": "sig", "alg": "RS256"}


KEY_A = KeyPair("kid-a")
KEY_B = KeyPair("kid-b")       # a second, rotated-in key
KEY_OTHER = KeyPair("kid-a")   # same kid as KEY_A but a different key (an attacker's)


class FakeJwks:
    """Async JWKS fetcher. `keys` is what the "issuer" currently publishes; `fail` makes the next fetches raise."""

    def __init__(self, *pairs: KeyPair):
        self.keys = [p.jwk for p in pairs]
        self.calls = 0
        self.fail = False
        self.body: object | None = None  # overrides the response body (malformed JWKS tests)

    async def __call__(self, url: str) -> dict:
        self.calls += 1
        if self.fail:
            raise ConnectionError("synthetic jwks outage")
        return self.body if self.body is not None else {"keys": list(self.keys)}  # type: ignore[return-value]


def token(pair: KeyPair = KEY_A, sub: str | None = "user-a", iss: str = ISSUER, aud: str = AUDIENCE, exp_in: int = 300,
          nbf_in: int | None = None, headers: dict | None = None, **claims) -> str:
    now = int(time.time())
    payload = {"iss": iss, "aud": aud, "iat": now, "exp": now + exp_in, **claims}
    if sub is not None:
        payload["sub"] = sub
    if nbf_in is not None:
        payload["nbf"] = now + nbf_in
    return jwt.encode(payload, pair.private, algorithm="RS256", headers={"kid": pair.kid, **(headers or {})})


def bearer(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def oidc_settings(**kw):
    kw.setdefault("auth_mode", "oidc")
    kw.setdefault("auth_issuer", ISSUER)
    kw.setdefault("auth_audience", AUDIENCE)
    return make_settings(**kw)


def install_fake_jwks(app, fake: FakeJwks) -> FakeJwks:
    app.state.auth = OidcVerifier(app.state.settings, fetcher=fake)
    return fake
