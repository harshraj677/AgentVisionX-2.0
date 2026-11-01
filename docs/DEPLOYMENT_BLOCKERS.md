# Before Any Public or Shared Deployment: Required Controls and Design Decisions

> **Update (Phase 2 hardening):** items 1, 2 (backend side), 3 (design), 4, 5 and 6 (design) now exist in code or in `deploy/`: verified-token auth and owner isolation (`app/auth/`), rate limits, security headers, trusted hosts, docs hidden, least-privilege DB roles, Caddy TLS, encrypted backups. See [DEPLOYMENT.md](DEPLOYMENT.md). Still open: the mobile Auth0 login, the Auth0 tenant, a real AWS deployment, a recorded restore rehearsal with real data, the privacy/legal review, device and load testing. The tables below describe the state **before** this phase and are kept as history.

Scope: a review of the current exposure boundaries. **No authentication or deployment change is implemented in Phase 8.16.** This lists what is missing and the decisions to make first. Today's supported setup is one trusted developer machine, with a phone on the same home Wi-Fi.

## What is exposed today (from the code)

| Fact | Evidence | Consequence |
|---|---|---|
| The backend listens on `0.0.0.0:8000` for phone access, plain HTTP | README start commands; no TLS or `TrustedHost`/HTTPS-redirect middleware in `app/` | Anyone on the same network can call it, and traffic (prompts, document text, the scope key) is readable on that network. |
| **No caller authentication on any route.** Chat, privacy, optimize and research need no credential | `app/api/routes.py` | Anyone who reaches the port can spend your Gemini and Tavily quota and read `/health` (which reveals which providers are configured). |
| Documents are separated only by the `X-Document-Scope` header: a random key chosen by the app, hashed server-side | `app/documents/scope.py` | A caller-supplied bearer value, not an identity. Whoever has the key has the documents; a leaked or guessed header is full access to that scope. There is no way to recover, rotate, revoke or list scopes. |
| Interactive API docs (`/docs`, `/openapi.json`) are on by default | FastAPI defaults; not disabled in `create_app` | Gives an attacker the full API map. |
| No rate limiting or per-caller quota. Size limits exist (`MAX_REQUEST_BYTES`, `DOCUMENT_MAX_UPLOAD_BYTES`, page/char/chunk caps) | grep of `app/` finds no limiter | Brute force, quota exhaustion and cost abuse are unbounded; each Ask triggers an embedding call plus a model call. |
| CORS allow-list from `CORS_ORIGINS` (browsers only; native apps ignore it) | `main.py` | Not a security boundary for the phone app. |
| Single process, console logs only, no metrics or alerting; the privacy engine is heuristic | Phase 8.15 README | Incidents would be hard to detect and reconstruct. |
| Database bound to `127.0.0.1`, strong password, named volume | README setup, `docker inspect` | Good. Keep it that way; never publish port 5432. |
| Secrets only in `backend/.env` (git-ignored); the mobile app holds no keys | Phase 8.15 diff review | Good. No rotation procedure exists. |

## Minimum controls before any public/shared deployment

Each item is a **blocker**: do not expose the service beyond a trusted LAN until it is addressed.

1. **Real authentication and authorization.** Every API route (not only documents) must require a verified identity (for example OIDC / a managed identity provider issuing short-lived tokens, validated by the backend). Chat/research must also be authorized, because they spend money.
2. **Scope isolation bound to the authenticated identity.** `owner_scope` must be derived from the verified user ID in the token, never from a header the caller chooses. Needs a migration for the owner column (today it stores SHA-256 of the client key) and a decision on existing data (see decisions). The existing SQL filtering by owner on every query is the right shape and should be kept; the isolation tests (`test_documents_postgres*.py`) must be extended with two authenticated identities.
3. **TLS.** Terminate HTTPS at a reverse proxy or platform load balancer with a valid certificate; the app must use `https://` only (Android release builds block cleartext `http://` by default). Backend reachable only through the proxy; HSTS on.
4. **Rate limiting and abuse limits.** Per-identity and per-IP limits on all routes, tighter on chat/ask/research/upload; keep the body-size limits; set concurrency and timeout limits at the proxy; per-user daily quotas to cap provider spend.
5. **Restricted API surface.** Disable `/docs`/`/openapi.json` (or put behind auth), restrict `/health` details, set explicit allowed hosts and origins, never run `--reload` or bind `0.0.0.0` outside the proxy network.
6. **Secrets and rotation.** A secret manager (not a file on a laptop) for Gemini, Tavily and database credentials; a documented rotation procedure with the key restricted by API/quota; separate keys per environment; the test database password `pw` must never exist outside local disposable containers.
7. **Database operations.** Managed or hardened PostgreSQL with TLS, least-privilege application role (no superuser; the app currently uses `postgres`), automated backups with retention, **a completed and recorded restore rehearsal** (`docs/BACKUP_RESTORE.md`), and a stated recovery point/time objective. Encrypt backups and volumes: embeddings and text are sensitive.
8. **Logging, monitoring, incident response.** Central log shipping with the existing no-secret/no-content rules, uptime and error alerts, an audit trail of who accessed what, and a defined retention and deletion policy for user documents.
9. **Privacy/legal review.** Document text and passages go to third-party providers (Gemini, Tavily); the detector is heuristic and "not privacy-safe" claims must stay out of marketing. A data-processing and retention statement is needed before real users upload documents.
10. **Verification gate.** Physical-device testing (`docs/DEVICE_VERIFICATION.md`), screen-level UI tests, a dependency/vulnerability scan, and a load test, none of which exist yet.

## Design decisions: status (updated Phase 8.17b)

Approved directions are recorded in the Decision record of [AUTH_ARCHITECTURE.md](AUTH_ARCHITECTURE.md): managed OIDC in principle (Auth0 first candidate, not final); one owner per user, no sharing; legacy data L1 only if the legacy tables are verified empty at cutover (read-only check on 2026-10-18 found 0 rows in all four; repeat at cutover); Expo development build for auth testing; per-user local chat history; RLS deferred; retention 90-day audit and 7 daily + 4 weekly backups; local development only (no public deployment).

**Still open (need your approval):** final identity provider and the device spike (F1-F2), Android package name (F3), redirect strategy (F4), hosting direction (F5, not needed while local-only), handling of existing local chat history (D5a), legal/privacy questions about the backup tail after account deletion (D7a). Evidence and unknowns: [AUTH_PROVIDER_AND_HOSTING.md](AUTH_PROVIDER_AND_HOSTING.md).

**Still true, nothing changed:** none of the minimum controls above exists in code. No authentication, TLS, rate limiting, least-privilege role, automated backup or tested restore of real documents. Public deployment remains blocked.

The proposed design for items 1, 2 and 4-7, with options, a route matrix, a threat model and a migration plan, is in [AUTH_ARCHITECTURE.md](AUTH_ARCHITECTURE.md) (proposal only, not implemented).

Until these are decided and implemented, describe the project as a development-stage MVP for a trusted machine, not as a deployable service.
