# 01. Repository and feature inventory

Date 2026-12-11, base commit `e6e555b`. Parts: `backend/` (FastAPI, Python), `web/` (Next.js), `mobile/` (Expo),
`deploy/` (Docker Compose, Caddy, scripts), `docs/`.

Status words: **V** implemented and verified by executing it; **NFT** implemented but not fully tested; **PART** partially
implemented; **NI** not implemented; **BLOCKED** by environment or credentials. "Verified with" says what stood in for the
outside world. No product feature was found to be only a mock-up, and none is broken outright.

| Feature | Status | Verified with | Notes / report |
|---|---|---|---|
| Multi-agent orchestration (router, planner, scheduler, five agents) | V | scripted + real Gemini | 05, 08 |
| Web search and research with citations | V | real Tavily + Gemini (3 searches) | 08 |
| Plain chat endpoint | V | real Gemini (1 call) + mocked | 08 |
| Single-question research endpoint | NFT | mocked | existing tests only |
| Execution graph, events, WebSocket, polling fallback, cancel | V | real server, browser | 06 |
| History, replay, JSON export | V | real files, browser | 06 |
| Recovery of a run after a server crash | PART | real kill and restart | reads "running" for 660 s |
| Token accounting | V | real Gemini + simulated | 09 |
| Cost estimates from user prices | V | simulated + browser | never an invoice; 09 |
| Budgets | PART | mocked | warns only; can read "ok" with unpriced calls |
| Input privacy detection and redaction | PART | labelled sets | misses and false positives; 07 |
| Response privacy | NFT | existing tests | no labelled set run for replies |
| Prompt-injection handling for documents | PART | mocked + real | BUG-007 |
| Prompt optimiser | NFT | existing tests | usefulness not evaluated |
| Document upload, parsing, local OCR | V | real parsers and Tesseract | clean English only; 11 |
| Document questions with page references | V | real Gemini embeddings and answers, disposable PostgreSQL | 08 |
| Provider routing, retries, circuit breaker, failover | NFT | simulated | never observed live between two providers; 10 |
| Gemini adapter | V | real | 08 |
| OpenAI, Claude, xAI, DeepSeek adapters | BLOCKED (live) | simulated HTTP | no keys; 10 |
| Prompt Playground | V | scripted model, browser | 12 |
| Evaluations and model judge | V | scripted model, browser | judge quality not evaluated |
| Activity, Agents, Analytics, Performance, Usage screens | V (load and fit) | stand-in data | chart values not all checked |
| Provider settings (admin only) | V | mocked identity | none changed |
| Sign-in (Auth0 / OIDC) | NFT | locally signed tokens | real Auth0 login not performed |
| Per-user isolation | V | locally signed tokens | 07 |
| Rate limiting and request size limits | V | mocked | held in one process |
| Web voice input and read-aloud | NFT | stubbed speech | no real microphone |
| Web app responsive layout | V | Edge at 3 widths | 03 |
| Mobile app screens | NFT / BLOCKED on device | unit tests and bundle only | 04 |
| Mobile voice input | NI | n/a | marked "Coming soon" in the app |
| Production deployment (Compose, Caddy, CloudWatch) | NFT | image build and data volume only | nothing was deployed |
| Backup and restore scripts | NFT | not run in this audit | |
| OpenTelemetry export, shared message broker, invoice reconciliation | NI | n/a | future work |

API surface seen in `backend/app/api/`: chat, privacy, optimise, router models, research, executions (with graph, logs,
events, plan, agents, cancel, WebSocket), documents, usage, cost and prices, providers, playground prompts, evaluations,
performance, health and readiness.
