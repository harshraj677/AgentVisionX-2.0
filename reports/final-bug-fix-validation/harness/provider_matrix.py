"""Failover, provider by provider. SIMULATED: each primary is the application's real adapter talking to a fake
transport (hosted SDKs: a mock HTTP transport; Gemini: a fake SDK client raising the SDK's own error types); the router,
error translation and usage ledger are the real code. No request leaves the machine.
With --real-gemini, also three checks against the real Gemini service (a success, an invalid key, an unknown model).
Usage: python provider_matrix.py <output.json> [--real-gemini]"""
import asyncio
import io
import json
import logging
import sys
from types import SimpleNamespace

from common import BACKEND

import httpx2
from google.genai import errors

from app.core.config import Settings
from app.providers.base import ProviderError
from app.providers.gemini import GeminiProvider
from app.providers.hosted import AnthropicProvider, DeepSeekProvider, OpenAIProvider, XAIProvider
from app.router.classifier import UNKNOWN
from app.router.router import RoutedFailure
from app.schemas.chat import ChatMessage
from app.usage.context import UsageScope, usage_scope
from app.usage.store import UsageStore
from tests.helpers import make_router, make_settings

KEY = "sk-test-" + "Zx81Qm4v" * 4
CLASSES = {"gemini": GeminiProvider, "openai": OpenAIProvider, "anthropic": AnthropicProvider, "xai": XAIProvider,
           "deepseek": DeepSeekProvider}
HTTP = {"server_error": 500, "rate_limit": 429, "overload": 503, "unknown_model": 404, "invalid_key": 401, "quota": 402}
FAILS_OVER = ("connection_failure", "server_error", "timeout", "rate_limit", "overload", "unknown_model")
REJECTED = ("invalid_key", "quota")
LOG = io.StringIO()
logging.getLogger("agentvision").addHandler(logging.StreamHandler(LOG))
logging.getLogger("agentvision").setLevel(logging.DEBUG)


def hosted_reply(name):
    if name == "anthropic":
        return httpx2.Response(200, json={"id": "m", "type": "message", "role": "assistant", "model": "model-x",
                                          "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn",
                                          "stop_sequence": None, "usage": {"input_tokens": 3, "output_tokens": 4}})
    return httpx2.Response(200, json={"id": "c", "object": "chat.completion", "created": 0, "model": "model-x",
                                      "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "ok"}}],
                                      "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}})


def adapter(name, scenario):
    settings = make_settings(**{f"{name}_api_key": KEY, f"{name}_model": "model-x", "router_enabled_providers": name})
    provider = CLASSES[name](settings)
    if name == "gemini":
        async def generate(**kwargs):
            if scenario == "success":
                usage = SimpleNamespace(prompt_token_count=3, candidates_token_count=4, total_token_count=7)
                return SimpleNamespace(text="ok", usage_metadata=usage)
            if scenario == "timeout":
                raise TimeoutError
            if scenario == "connection_failure":
                raise ConnectionError(f"offline {KEY}")
            # Gemini reports an exhausted daily quota as 429 as well.
            code = 429 if scenario == "quota" else HTTP[scenario]
            message = "quota exceeded for requests per day" if scenario == "quota" else f"bad {KEY}"
            raise errors.APIError(code, {"error": {"code": code, "message": message, "status": "X"}})

        provider._client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate)))
        return provider

    def handler(request):
        if scenario == "success":
            return hosted_reply(name)
        if scenario == "timeout":
            raise httpx2.ReadTimeout("slow", request=request)
        if scenario == "connection_failure":
            raise httpx2.ConnectError("offline", request=request)
        return httpx2.Response(HTTP[scenario], json={"error": {"message": f"bad {KEY}", "type": "x"}})

    client = provider._get_client()
    provider._client = client.with_options(http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
    return provider


def attempt(primary, backup, first, second, priority=None):
    providers = {primary: adapter(primary, first), backup: adapter(backup, second)}
    router = make_router(providers, router_provider_priority=priority or f"{primary},{backup}",
                         router_retry_base_delay_seconds=0)
    store = UsageStore(":memory:")
    router.recorder = store.record_call
    token = usage_scope.set(UsageScope("matrix"))
    try:
        plan = router.plan(UNKNOWN, None, None, None, False)
        out = asyncio.run(router.execute(plan, [ChatMessage(role="user", content="hi")], "rid"))
        got = {"result": "answered", "by": out.selected.provider, "fallback": out.info().fallback_used,
               "reason": out.info().fallback_reason, "attempts": [(a.provider, a.outcome) for a in out.info().attempts]}
    except RoutedFailure as failure:
        got = {"result": "rejected", "code": failure.error.code, "attempts": [(a.provider, a.outcome) for a in failure.attempts]}
        assert KEY not in failure.error.message
    except Exception as exc:  # anything else is a failure of the adapter itself
        got = {"result": "crashed", "code": type(exc).__name__}
    finally:
        usage_scope.reset(token)
    got["usage"] = {name: {"failures": s["failures"], "total_tokens": s["total_tokens"], "backup_calls": s["backup_calls"]}
                    for name, s in store.provider_stats("matrix").items()}
    return got


def main(out):
    rows = []

    def row(provider, scenario, expected, got, ok, kind="simulated"):
        rows.append({"provider": provider, "scenario": scenario, "kind": kind, "expected": expected,
                     "actual": got, "status": "PASS" if ok else "FAIL"})

    for name in CLASSES:
        backup = "openai" if name == "deepseek" else "deepseek"
        got = attempt(name, backup, "success", "success")
        row(name, "success", "primary answers", got, got.get("by") == name and not got["fallback"])
        for scenario in FAILS_OVER:
            got = attempt(name, backup, scenario, "success")
            row(name, scenario, f"{backup} answers, fallback reported", got, got.get("by") == backup and got["fallback"])
        for scenario in REJECTED:
            got = attempt(name, backup, scenario, "success")
            row(name, scenario, "rejected, no other provider called", got,
                got["result"] == "rejected" and len(got["attempts"]) == 1)
        got = attempt(name, backup, "server_error", "server_error")
        row(name, "all_unavailable", "rejected after trying both", got,
            got["result"] == "rejected" and [p for p, _ in got["attempts"]][-1] == backup)
        got = attempt(name, backup, "server_error", "invalid_key")
        row(name, "backup_fails", "rejected with the attempts listed", got, got["result"] == "rejected" and len(got["attempts"]) >= 2)
        got = attempt(name, backup, "success", "success", priority=f"{backup},{name}")
        row(name, "priority_order", f"{backup} is called first", got, got.get("by") == backup and not got["fallback"])
        got = attempt(name, backup, "server_error", "success")
        usage = got["usage"]
        row(name, "usage_after_failover", "tokens credited to the backup; failed call has none", got,
            usage.get(backup, {}).get("total_tokens") == 7 and usage.get(backup, {}).get("backup_calls") == 1
            and usage.get(name, {}).get("failures") == 1 and not usage.get(name, {}).get("total_tokens"))
    row("all", "key_never_logged", "the key appears in no log line", {"log_chars": len(LOG.getvalue())}, KEY not in LOG.getvalue())

    if "--real-gemini" in sys.argv:
        real = Settings(_env_file=BACKEND / ".env", database_url=None)

        def call(settings, model=None):
            provider = GeminiProvider(settings)
            try:
                result = asyncio.run(provider.generate([ChatMessage(role="user", content="Reply with the word ready.")], model))
                return {"result": "answered", "model": result.model, "total_tokens": result.usage.total_tokens,
                        "usage_source": result.usage.source}
            except ProviderError as exc:
                return {"result": "rejected", "code": exc.code}

        got = call(real)
        row("gemini", "success", "an answer with provider-reported usage", got,
            got.get("usage_source") == "provider", "real")
        got = call(Settings(_env_file=None, gemini_api_key="AIza" + "0" * 35, gemini_model=real.gemini_model))
        row("gemini", "invalid_key", "provider_auth_error", got, got.get("code") == "provider_auth_error", "real")
        got = call(real, "gemini-no-such-model")
        row("gemini", "unknown_model", "model_not_found", got, got.get("code") == "model_not_found", "real")

    open(out, "w", encoding="utf-8").write(json.dumps(rows, indent=1))
    print(len(rows), "rows;", sum(r["status"] == "PASS" for r in rows), "pass")
    for r in rows:
        if r["status"] == "FAIL" or r["kind"] == "real":
            print(r["status"], r["kind"], r["provider"], r["scenario"], {k: v for k, v in r["actual"].items() if k != "usage"})


main(sys.argv[1])
