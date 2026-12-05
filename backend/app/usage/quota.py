"""Provider quota, only from what a provider officially exposes. Never derived from this app's own counters."""
import time

import httpx

from app.core.config import Settings

TAVILY_USAGE_URL = "https://api.tavily.com/usage"  # docs.tavily.com/documentation/api-reference/endpoint/usage


def _entry(provider: str, available: bool, message: str, **values) -> dict:
    return {"provider": provider, "available": available, "message": message, "unit": None, "used": None,
            "limit": None, "remaining": None, **values}


GEMINI = _entry("gemini", False, "Quota information unavailable: the Gemini API does not report remaining quota or "
                "rate limits. Your limits are shown in Google AI Studio.")


async def tavily_quota(settings: Settings, http: httpx.AsyncClient | None = None) -> dict:
    key = settings.tavily_api_key.get_secret_value() if settings.tavily_api_key else ""
    if not key:
        return _entry("tavily", False, "Quota information unavailable: Tavily is not configured.")
    client = http or httpx.AsyncClient()
    try:
        response = await client.get(TAVILY_USAGE_URL, headers={"Authorization": f"Bearer {key}"}, timeout=6)
        response.raise_for_status()
        account = response.json()["account"]
        used, limit = account["plan_usage"], account["plan_limit"]
        if not isinstance(used, int) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("no usable figures")
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return _entry("tavily", False, "Quota information unavailable: Tavily did not return usable figures.")
    finally:
        if http is None:
            await client.aclose()
    return _entry("tavily", True, "Plan credits reported by Tavily for the whole account (credits, not tokens). "
                  "Remaining is its limit minus its used figure.", unit="credits", used=used, limit=limit,
                  remaining=max(0, limit - used))


CACHE_SECONDS = 60  # dashboards refresh often; the provider is asked at most this often per key
_cache: dict[str, tuple[float, dict]] = {}


async def cached_tavily_quota(settings: Settings, clock=time.monotonic) -> dict:
    key = settings.tavily_api_key.get_secret_value() if settings.tavily_api_key else ""
    found = _cache.get(key)
    if found and clock() - found[0] < CACHE_SECONDS:
        return found[1]
    entry = await tavily_quota(settings)
    _cache[key] = (clock(), entry)
    return entry


async def provider_quota(settings: Settings) -> list[dict]:
    if settings.auth_mode == "oidc":  # account-wide operator figures are not any one user's information
        hidden = "Quota information unavailable: account-wide provider figures are not shown to individual users."
        return [GEMINI, _entry("tavily", False, hidden)]
    return [GEMINI, await cached_tavily_quota(settings)]
