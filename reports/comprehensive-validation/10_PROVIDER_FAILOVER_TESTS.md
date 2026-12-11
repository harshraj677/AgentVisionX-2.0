# 10. Provider failover

Date 2026-12-11. Scenarios: `harness/test_audit_failover_cost.py`, `backend/tests/test_router.py`,
`test_multi_provider.py`, `test_audit_regressions.py`.

## Per provider

| Provider | Key configured here | Enabled | Real test | Mock test | Status |
|---|---|---|---|---|---|
| Gemini | yes | yes | success, bad key, unknown model | yes | tested live and mocked |
| OpenAI | no | no | none | real SDK against simulated HTTP | live **BLOCKED** |
| Anthropic Claude | no | no | none | same | live **BLOCKED** |
| xAI Grok | no | no | none | same | live **BLOCKED** |
| DeepSeek | no | no | none | same | live **BLOCKED** |

No provider was enabled or paid for. A real switch from one provider to another has **never been observed**.

## Error translation (simulated, all four hosted adapters)

401 → `provider_auth_error`, 402 → `provider_quota_exhausted`, 404 → `model_not_found`, 429 → `rate_limited`,
503 → `provider_overloaded`, 400 → `provider_bad_request`, 500 and connection failure → `provider_error`,
read timeout → `provider_timeout`. All as expected.

## Policy (what the code does, verified)

| Primary fails with | Backup used? |
|---|---|
| timeout, rate limit, connection or 5xx error, overloaded, **model not found** | yes, in priority order |
| rejected key, exhausted quota, bad request, safety refusal, empty response | no, the error is reported |

- Same-model retries are bounded (`ROUTER_MAX_RETRIES`, 0–3): with 2, the primary was called 3 times, then the backup.
- Circuit breaker: three temporary failures block a model for 60 s, then it is tried again. Auth, model and quota failures
  block immediately.
- A per-agent primary provider is honoured; other agents follow the priority list.
- The priority list ignores price: if an administrator lists a more expensive backup, it is used.
- With Gemini, quota exhaustion arrives as HTTP 429 and is treated as a rate limit, so it **does** fail over.

## BUG-001 (fixed)

Before: the first request with a rejected key failed correctly, but the model was then marked unavailable and **later
requests silently went to the backup**. This contradicted the stated policy and could send data to a second provider
unnoticed. After: the request still reports the problem until the key is fixed or the provider is turned off. Verified with
scripted providers (FAIL-19, FAIL-20) and with a real Gemini rejection plus a stand-in backup.

Remaining: the block expires after the cooldown, so about once a minute a request tries the primary again and gets the same
error.

## Not tested

Live multi-provider failover; real 429 and timeout behaviour; per-provider token figures from real OpenAI, Anthropic, xAI or
DeepSeek responses.
