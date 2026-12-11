# Real versus simulated

| Component | Used for real | Simulated or not run |
|---|---|---|
| Gemini (`gemini-2.5-flash`, plus embeddings) | planted-instruction tests, end-to-end documents and five agents, 4 provider tests and repeats, 3 failover checks | rate limit, quota, timeout and overload: simulated |
| Tavily | the five-agent run and the real-provider tests | |
| OpenAI, Anthropic, xAI, DeepSeek | **nothing** (no keys): BLOCKED | the real adapters against a fake local server |
| PostgreSQL + pgvector | real server in a throwaway container: tests, end-to-end, backup and restore | your own database was not touched |
| SQLite history and usage | temporary or in-memory copies | |
| Tesseract OCR | real, English only | |
| Privacy engine (Presidio + spaCy small) | real, local | |
| Browser | Microsoft Edge on the built web app | the model behind it was a stand-in |
| Mobile | unit tests, type check, Android bundle | no device or emulator: BLOCKED |
| Auth0 | token checks with locally signed test keys | real sign-in: BLOCKED |
| Docker | image built; data volume check | no deployment |

## Real call volume

End-to-end ledger: 59 Gemini, 4 Tavily, 27 embedding calls (`evidence/live_call_ledger.json`). In addition about 120
Gemini calls for the planted-instruction runs and a few for the provider tests. No invoice was checked.

## Provider by provider

S = simulated, R = real.

| Scenario | Gemini | OpenAI | Anthropic | xAI | DeepSeek |
|---|---|---|---|---|---|
| Success | pass S, R | pass S | pass S | pass S | pass S |
| Connection failure, server error, timeout, rate limit, overload | pass S | pass S | pass S | pass S | pass S |
| Unknown model | pass S, R | pass S | pass S | pass S | pass S |
| Invalid key | pass S, R | pass S | pass S | pass S | pass S |
| Quota exhausted | **fail S** | pass S | pass S | pass S | pass S |
| All unavailable; backup fails | pass S | pass S | pass S | pass S | pass S |
| Administrator priority; usage after failover | pass S | pass S | pass S | pass S | pass S |

A separate simulated check confirms no key appears in logs. A provider is used only when an administrator enables it; a key
alone does not enable it. Capability differences between providers are covered by the backend tests only.
