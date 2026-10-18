# Authentication and Access-Control Architecture (Phase 8.17: design only)

**Status: PROPOSAL. Nothing in this document is implemented.** No dependency was installed, no schema changed, no provider registered, no account created, no data migrated. Nothing here has been tested; every security property below is a *requirement to be tested*, not a claim. Physical-phone and production-security testing have not occurred.

Companion documents: [DEPLOYMENT_BLOCKERS.md](DEPLOYMENT_BLOCKERS.md) (what is missing today), [BACKUP_RESTORE.md](BACKUP_RESTORE.md), [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md).

## Decision record (reviewed by the owner; recorded 2026-10-18)

Status of the whole document: still design only. Decisions below are *approved directions*; none is implemented. Evidence and unknowns: [AUTH_PROVIDER_AND_HOSTING.md](AUTH_PROVIDER_AND_HOSTING.md).

| ID | Decision | Conditions / how it changes the design |
|---|---|---|
| **D1** | **Managed OIDC approved in principle.** Auth0 is the first candidate, **not** a final selection. | Compared with Amazon Cognito (2026-10-18). Final choice only after a device spike (sign-in, silent refresh, rotation with reuse detection, FastAPI token validation, logout). **Final provider still needs your approval.** No provider registered, no account created. |
| **D2** | **One owner per user. No sharing, no workspaces.** | The `workspaces`/`memberships` ideas in §2 stay *out of scope*; schema keeps only `owner_user_id`. Any future sharing is a separate design. |
| **D3** | **L1 only if a fresh read-only check shows every legacy data table empty at cutover.** If rows exist: stop, present L2 as a separate approval. Never auto-assign to the first user. Nothing deleted or migrated now. | Check run 2026-10-18 16:40 UTC, read-only session on `agentvision`: `rag_documents` 0, `rag_document_pages` 0, `rag_chunks` 0, `rag_document_events` 0. **This is a point-in-time observation, not a cutover check**; repeat it, with a fresh backup, immediately before cutover. |
| **D4** | **Expo development build approved** for real auth testing. Keep the `agentvisionx` scheme unless the provider's verified redirect rules force a reviewed change. | Verified: Expo Go cannot be used for OAuth/OIDC. The Auth0 SDK allows `customScheme: "agentvisionx"`, so no scheme change is needed (callback path still contains the package name). **Revised:** `mobile/app.json` has no `android.package`; one must be chosen. Auth0 discourages custom schemes: plan Android App Links before any release. |
| **D5** | **Local chat history isolated per authenticated user.** Logout clears the active user's in-memory state and caches; persisted history stays under that user's own key where feasible; one user's history is never shown to another. | Storage key becomes per user (e.g. `agentvision.conversations.v2.<hash of internal user id>`); the in-memory conversation context and document caches are cleared on logout/user switch. New open point D5a below: what happens to the existing unscoped history. |
| **D6** | **PostgreSQL RLS deferred** to a later, separately reviewed phase, after application authorization and cross-user isolation tests pass. | Removed from the phase plan in §7 (Phase 6 "optional RLS" is now out of scope). |
| **D7** | **Retention starting policy:** audit events 90 days; backups 7 daily + 4 weekly recovery points. Account deletion must revoke/block access promptly and delete user-owned application data through a documented, tested process. | See "Retention: honest consequences" below. Legal/compliance claims are not made. |
| **D8** | **Local development only.** No public deployment. | Hosting comparison and security prerequisites prepared, nothing deployed ([AUTH_PROVIDER_AND_HOSTING.md](AUTH_PROVIDER_AND_HOSTING.md) §3). |

### Revised assumptions (changes to the sections below)

1. **Mobile library:** §5 assumed `expo-auth-session`. If Auth0 is chosen the preferred client is `react-native-auth0` (credentials stored encrypted by the SDK, refresh handled by it). Either way the app talks to one internal `authService` module so the choice is replaceable. Compatibility of `react-native-auth0` 5.x (documented for Expo 53+, RN 0.78+) with this project's Expo SDK 57 / RN 0.86 is **unverified**.
2. **Redirects:** custom scheme for development builds; Android App Links (HTTPS) required before release (needs package name + signing-certificate SHA-256 fingerprint; debug and release fingerprints differ).
3. **Backend claims are provider-specific:** Auth0 access tokens use `aud` = the API Identifier (an Auth0 *API* must be created); Cognito access tokens use `client_id` and `token_use=access`. The validator will be configured per provider and tested against both formats.
4. **Revocation latency:** offline JWT validation cannot see revocation (Cognito documents this); we rely on short access-token lifetimes plus our own `users.disabled_at` check on every request.
5. **Database roles and RLS:** least-privilege roles stay in scope; RLS does not (D6).
6. **Package name:** a lowercase `android.package` (and `ios.bundleIdentifier` if iOS is ever built) must be chosen before any provider registration; it is a permanent identity.

### Retention: honest consequences of D7

- **Audit events: 90 days.** Needs a scheduled purge job (does not exist). Audit rows hold codes and IDs only.
- **Backups: 7 daily + 4 weekly.** Today **no automated backups exist at all**, and the restore procedure has only been rehearsed on an empty database. This policy is a target, not a state.
- **Account deletion vs backups:** data deleted from the live database remains in older backups until they expire: up to the oldest weekly point (about **4 weeks**) after deletion. Mitigations: keep a **deletion ledger** (user IDs deleted and when) and re-apply it after any restore before the data is used; state the tail in the privacy notice.
- **Prompt revocation:** deletion first sets `deletion_requested_at` (new requests get `403`), then deletes documents, pages, chunks and embeddings (cascade), anonymises events, removes the `users` row, and asks the provider to delete or disable the identity. Each step needs a test; the provider-side deletion mechanism for either candidate is *unverified*.
- **Not decided / flagged:** whether any legal regime applies (for example data-protection erasure deadlines), whether a ~4-week backup tail is acceptable under it, and whether Gemini/Tavily-side retention of already-sent text can be controlled. These need your judgement or legal advice; no compliance guarantee is made here.

## 0. Facts verified in the repository (2026-10-18)

- Git: branch has uncommitted work from earlier phases (HEAD `6fa2040`); nothing from this phase except this file.
- **Every document route takes `owner: str = Depends(owner_scope)`** (`backend/app/api/routes.py`); `owner_scope` hashes the caller-supplied `X-Document-Scope` header (`backend/app/documents/scope.py`).
- **The store is already parameterised by an opaque `owner` string on every method** (`create_document`, `get_document`, `list_documents`, `get_pages`, `replace_pages`, `update_document`, `store_chunks`, `search`, `delete_document`, `add_event`, `claim_indexing`, `recover_stale`; `PostgresDocumentStore`, protocol at `store.py:58-71`). Every table carries `owner_scope text NOT NULL` (`rag_documents`, `rag_chunks`, `rag_document_events`; `001_documents.sql`). **Consequence: swapping the identity source is a one-seam change (the FastAPI dependency); the SQL filtering shape is already right.**
- Chat, privacy scan/redact, optimize, router/models and research have **no** dependency on any identity (`routes.py:64-105`).
- Indexing is **not** a background worker: it runs inside the request (`asyncio.to_thread`) holding a DB lease (`indexing_started_at`). The owner travels as a function argument.
- No auth library is installed (`requirements.txt` has no JWT package; `mobile/package.json` has no `expo-auth-session`, `expo-web-browser` or `expo-secure-store`). `mobile/app.json` already sets URL scheme `agentvisionx`.
- Mobile stores the scope key and **all conversation history in unscoped AsyncStorage** (`agentvision.documentScope.v1`, `agentvision.conversations.v1`).
- CORS allows only `GET`/`POST` and all headers (`main.py`); `/docs` and `/openapi.json` are on; no rate limiting; `/health` reveals which providers are configured.
- Live `agentvision` database: 0 documents, 0 chunks (inspected Phase 8.16). This materially lowers the cost of every legacy-data option below.

## 1. Identity and authentication: options and recommendation

Requirements: Expo (React Native) public client, FastAPI resource server, one developer maintaining it, personal data inside (documents), no ability to rely on a secret in the app binary.

| Option | Security | Maintenance burden | Mobile sign-in | Backend validation | Recovery / revocation | Cost / lock-in | Dev & tests |
|---|---|---|---|---|---|---|---|
| **A. Managed OIDC/OAuth provider** (e.g. Auth0, Clerk, AWS Cognito, Firebase Auth, Microsoft Entra External ID: standard OIDC) | Provider owns password storage, MFA, breach handling, brute-force defences | Lowest: no password/recovery/email code to own | Authorization Code + PKCE in the system browser (`expo-auth-session` + `expo-web-browser`) | Verify RS256/ES256 JWT locally against the provider's JWKS (issuer, audience, exp, nbf, alg pinned) | Provider-managed reset flows; refresh-token rotation and revocation in the provider; account disable = stop issuing tokens | Free tiers exist but terms/limits change: **verify current pricing before choosing; none is assumed here**. Lock-in limited if backend only uses standard OIDC claims (`iss`, `sub`) and not provider SDKs | Backend tests mint tokens with a test key pair and a fake JWKS: no network. Local manual testing needs a dev tenant of the provider |
| **B. Self-hosted OIDC server** (Keycloak, authentik, Ory, Zitadel) | Strong if kept patched; you own configuration, upgrades, TLS, backups of identity data and email delivery | High for a solo developer: another stateful service to secure, patch, back up and monitor | Same PKCE flow | Same JWKS validation | You build recovery, SMTP, admin procedures | No per-user fee; operational cost and risk are yours; a compromised IdP compromises everything | Can run in local Docker (a new container: needs approval at that time) |
| **C. Custom username/password in FastAPI** (own tables, bcrypt/argon2, own JWT issuing) | Highest risk: credential storage, reset, lockout, enumeration, session revocation all become your code | Highest | Custom screens | You are the issuer | You build everything | None external | Easy to test, easy to get wrong |
| **D. Social-only sign-in directly with Google/Apple** | Good, but you still need your own session/token layer for the API | Medium | Provider SDK per platform | Must verify each provider's tokens | Each provider differently | Platform rules (Apple requires Sign in with Apple when other social logins are offered on iOS) | Awkward to test |

**Recommendation: A, a managed OIDC provider, used only through standard OIDC (discovery document, JWKS, Authorization Code + PKCE).** Rationale: smallest security surface for one maintainer; the backend becomes a pure *resource server* that stores no credentials; the same backend code works with any compliant provider (including a later move to B) because it depends only on `iss`, `aud`, `sub`, `exp` and a JWKS URL. Reject C. D only if the product deliberately wants Google/Apple only.

Choosing the specific vendor (decision D1) should compare: free-tier user limits and price at your expected scale, refresh-token rotation + revocation support, custom-scheme redirect support for Android, email-verification/MFA options, data residency, and an exit path (can you export users?). That comparison needs current vendor documentation and is intentionally not made here.

### Backend token validation (requirements)

- Library: a maintained JWT/JOSE library (e.g. PyJWT with `cryptography`, or Authlib). **Not installed; installation needs approval in the implementation phase.**
- Accept only `RS256`/`ES256` (configurable allow-list); reject `none` and all HMAC algorithms (prevents algorithm-confusion). Require `iss` exactly equal to config, `aud` equal to the API's audience (an API identifier distinct from the mobile client ID), `exp`, `nbf`, `iat` with ≤60 s clock leeway, and `sub`.
- JWKS: fetched from the issuer's discovery document over HTTPS only, cached in memory with TTL, refetched at most once per N seconds on an unknown `kid` (avoids both stale keys and a fetch-per-request DoS); if the JWKS endpoint is down, keep serving with cached keys until a hard maximum age, then fail closed with `503 auth_unavailable` (distinct from 401).
- Access tokens short-lived (provider setting, e.g. 5–15 min); backend **never** accepts refresh tokens or ID tokens as API credentials (check `token_use`/`typ`/`azp`/scope as the provider provides).
- Required scope/claim for API use (e.g. `agentvision.api`); role claims are *not* trusted for authorization in v1 (single role: user).
- Identity key = `(iss, sub)`, never email (emails change, can be reassigned, and may be unverified). Email, if stored at all, is informational and only when `email_verified`.
- Config: `AUTH_MODE` = `oidc` | `dev_header` | `disabled`, `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL` (optional override), `ENVIRONMENT`. Names are proposals. Startup **refuses** `disabled`/`dev_header` unless `ENVIRONMENT=development` **and** the server is bound to loopback or a private interface. All values are non-secret (no client secret exists: the mobile app is a public PKCE client).

## 2. Authorization and tenancy

### Concepts

- **User**: a row in `users`, created lazily (just-in-time) on first valid token: `id uuid` (internal, immutable), `(issuer, subject)` unique, `created_at`, `last_seen_at`, `disabled_at`, `deletion_requested_at`. Internal `id` (not the provider `sub`) is what other tables reference, so changing provider later means re-linking identities, not rewriting documents.
- **Tenant/workspace**: *not introduced in v1.* Recommended default: **single-owner documents** (each document belongs to exactly one user), **no sharing**. Rationale: every sharing feature multiplies the isolation test matrix and the retrieval-leak surface (RAG makes "who may see this passage" a security-critical query). The schema keeps room: a future `workspaces` + `memberships` table and `rag_documents.workspace_id` can be added additively; retrieval would then filter on `owner_user_id = $me OR workspace_id IN (my memberships)`. Decision D2.
- **Roles**: one role (`user`). An `admin` role is out of scope; operational tasks use the database/CLI under separate credentials, not an API role.

### Rules

| Operation | Rule |
|---|---|
| Upload | Authenticated active user; document created with `owner_user_id = me` from the token, never from the request body or a header |
| List | Only my documents; stale-recovery runs only for my rows (already per owner) |
| Get | Mine only |
| Privacy decision (redact/confirm) | Mine only; decision event records `user_id` |
| Index / re-index (retry) | Mine only; lease claim is conditional on owner |
| Ask | Every `document_ids` entry must be mine and `ready`; retrieval SQL filters `owner_user_id = me AND document_id = ANY(selected)`; the LLM is never trusted to enforce isolation |
| Delete | Mine only; cascade removes pages, chunks, embeddings; audit event keeps no content |
| Chat / optimize / privacy scan / research | Authenticated active user (not document-scoped, but identity-bound for rate limits, quotas and audit) |

### Unauthorized vs nonexistent

- No token, malformed/expired/invalid token → `401` with `WWW-Authenticate: Bearer error="invalid_token"` and the existing error envelope (`code: auth_required | auth_invalid`), generic message, request ID.
- Valid token, user disabled or deletion in progress → `403 account_disabled`.
- Someone else's or nonexistent document → **identical `404 document_not_found`** (already the behaviour; timing should not differ: same single indexed query).
- `403` is not used to reveal that a resource exists but belongs to someone else.
- Over-quota/rate-limited → `429` with `Retry-After`.

### Background and long-running work

Today indexing runs inside the authenticated request, so the owner is the function argument validated at entry. Rules to keep that safe, including if a queue/worker is added later:

1. Identity is validated **once at request entry**; the token is not needed afterwards and its expiry mid-indexing does not abort the job.
2. Jobs carry `owner_user_id` (the DB row already holds it); a worker loads the document by `id` **and** re-checks that the row's owner is the job's owner; it never derives identity from a token or header.
3. A worker re-checks `users.disabled_at IS NULL AND deletion_requested_at IS NULL` before writing chunks; if the user was deleted mid-job, the job aborts and writes nothing (the delete cascade plus this check closes the race where chunks would be written after deletion: needs an explicit test).
4. The lease and stale recovery stay owner-scoped (existing queries).

### Mapping existing scope IDs (legacy data): options

Existing rows have `owner_scope = SHA-256(client key)` and no user. Nothing is changed or migrated without your approval.

| Option | What happens | Pros | Cons / risk | Destructive? |
|---|---|---|---|---|
| **L1. Nothing to migrate** | Cut over while the live database still has 0 documents (true on 2026-10-18); old column left unused | Zero risk, zero code | Only valid if the count is still 0 at cutover; must be re-checked | No |
| **L2. One-time authenticated claim** | After sign-in the app sends the device's old scope key once to `POST /api/account/claim-legacy-scope`; server hashes it and runs `UPDATE … SET owner_user_id = me WHERE owner_scope = hash AND owner_user_id IS NULL` (atomic, one-time, rate-limited, audited); app then deletes the key | Preserves documents; proves possession of the old secret; no guessable mapping | Extra endpoint + tests; a user who lost the key (cleared app data) cannot claim | No |
| **L3. Assign all legacy data to a named first user** | Operator runs a reviewed SQL/CLI mapping `scope hash → user` | Simple for a single-person system | Bypasses proof of possession; wrong mapping hands data to the wrong person; manual | No, but irreversible in effect without a backup |
| **L4. Deliberately discard legacy scope data** | Delete rows whose `owner_user_id IS NULL` after notice | Simplest end state; no legacy code | **Destroys documents**; requires a verified backup (and a restore rehearsal with real rows) and your explicit approval | **Yes** |
| **L5. Keep anonymous dev mode** | `AUTH_MODE=dev_header` only in development | Convenient for local work | Must never run in production; guarded by the startup refusal in §1 | No |

Recommendation: **L1 if the table is empty at cutover, otherwise L2; L5 only for development; L4 only with your explicit written approval.** The server never auto-assigns orphan rows to whoever signs in first. Decision D3.

## 3. Proposed database changes (design only; a future migration `003`, additive)

```
users(id uuid pk, issuer text not null, subject text not null, email text null, created_at, last_seen_at,
      disabled_at null, deletion_requested_at null, unique(issuer, subject))

rag_documents   + owner_user_id uuid null references users(id) on delete cascade
rag_chunks      + owner_user_id uuid null            -- denormalised like owner_scope today, for direct filtering
rag_document_events + owner_user_id uuid null        -- no FK: audit record survives deletion; anonymised on account deletion
index: rag_documents(owner_user_id, uploaded_at desc); rag_chunks(owner_user_id, document_id)

audit_events(id bigserial pk, at timestamptz, user_id uuid null, action text, resource_type text, resource_id text null,
             outcome text, request_id text, details jsonb)   -- codes and counts only, never content, tokens or prompts
legacy_scope_claims(scope_hash text pk, user_id uuid, claimed_at)  -- only if L2
```

- Phase A adds nullable columns (existing rows and the current backend keep working). A later migration `NOT NULL`s `owner_user_id` and drops `owner_scope` **only after** cutover, verification and a backup, and is separately approved.
- The 768-dimension vector column, HNSW index and existing indexes are untouched.
- Defence in depth (decision D6: **deferred** to a later reviewed phase): PostgreSQL **Row-Level Security** on `rag_*` using `current_setting('app.user_id')`, set per transaction (`set_config(..., true)` inside the existing `_run` transaction wrapper). It turns a forgotten `WHERE owner…` into an empty result instead of a leak. Cost: every connection path (including migrations, backups, tests) must account for it, and policy bugs fail closed/open in new ways. Recommended **after** the application-level checks and tests exist, not instead of them.

## 4. API protections and operations

### Authentication dependency (proposal)

One FastAPI dependency `current_user` (validate token → load/create `users` row → reject disabled) used by *all* non-public routes, plus a **guard test** that fails if any route in `app.routes` lacks it unless listed in an explicit public allow-list (same style as the existing contract tests). `owner_scope`/`X-Document-Scope` is removed from the code path at cutover (deprecated behind `AUTH_MODE=dev_header` before that).

### Route authorization matrix

| Route | Public? | Required identity | Authorization rule | Unauthenticated | Other user's resource | Suggested limit (untuned) |
|---|---|---|---|---|---|---|
| `GET /health` | Yes, **minimal** (`status`, `version`) | none | none | 200 | n/a | per-IP 60/min |
| `GET /api/ready` | Yes, **minimal** (`status: ok\|degraded`) | none | Detailed `database` state and provider flags only for authenticated callers or a separate internal/loopback port | 200 minimal | n/a | per-IP 60/min |
| `GET /docs`, `/redoc`, `/openapi.json` | **No** in production (disabled); dev only | n/a | n/a | 404 | n/a | n/a |
| `POST /api/chat` | No | user | active user | 401 | n/a | per-user 30/min, daily token/cost cap |
| `POST /api/privacy/scan`, `/api/privacy/redact` | No | user | active user | 401 | n/a | per-user 60/min (CPU-heavy Presidio) |
| `POST /api/optimize` | No | user | active user | 401 | n/a | per-user 60/min |
| `GET /api/router/models` | No | user | active user | 401 | n/a | per-user 30/min |
| `POST /api/research` | No | user | active user | 401 | n/a | per-user 10/min and a daily cap (each call spends Tavily credits + a model call) |
| `POST /api/documents` (upload) | No | user | creates under `me`; size ≤ `DOCUMENT_MAX_UPLOAD_BYTES`; per-user document-count and total-bytes quota | 401 | n/a | per-user 10/hour, quota e.g. 100 documents (decision) |
| `GET /api/documents` | No | user | mine only | 401 | n/a (list is filtered) | per-user 60/min |
| `GET /api/documents/{id}` | No | user | owner = me | 401 | **404** | per-user 120/min |
| `POST /api/documents/{id}/privacy-decision` | No | user | owner = me | 401 | **404** | per-user 30/min |
| `POST /api/documents/{id}/reindex` | No | user | owner = me; lease check | 401 | **404** | per-user 10/hour (embedding cost) |
| `POST /api/documents/ask` | No | user | all ids owner = me and `ready` | 401 | **404** (same as nonexistent) | per-user 20/min, daily cap |
| `DELETE /api/documents/{id}` | No | user | owner = me | 401 | **404** | per-user 60/min |
| `POST /api/account/claim-legacy-scope` (only if L2) | No | user | one-time, rows with `owner_user_id IS NULL` only | 401 | n/a | per-user 5/hour |
| `DELETE /api/account` (new) | No | user | self only; re-authentication recommended | 401 | n/a | per-user 3/day |

Limits are starting points to be tuned from real usage, not measured values. Implementation: keyed by `user.id` (post-auth) and by client IP (pre-auth and for auth failures); in-process sliding window is acceptable for a **single** backend process and must move to shared storage (e.g. Redis, or at the proxy) if more than one process/instance is run. Proxy-level limits are the first line; app-level per-user limits protect provider spend.

### Request-size, upload and abuse limits

Keep the existing `MAX_REQUEST_BYTES`, `Content-Length` requirement (`411`) and upload caps (`DOCUMENT_MAX_UPLOAD_BYTES`, pages, chars, chunks). Add at the proxy: body-size cap, request/read timeouts, connection limits. Add per-user quotas (documents and stored bytes) and a daily provider-spend ceiling with a clear error (`quota_exceeded`).

### TLS and trusted proxies

TLS terminates at a reverse proxy or platform load balancer with a valid certificate; the backend listens only on loopback/private network. Uvicorn runs with `--proxy-headers` and `--forwarded-allow-ips` set to the **specific proxy address** (never `*`), otherwise per-IP limits and audit IPs can be spoofed via `X-Forwarded-For`. HSTS at the proxy. The mobile app must use `https://` only in production (Android release builds block cleartext HTTP by default). `--reload` and `0.0.0.0` are development-only.

### Secrets and API-key protection

Secret manager (not a file on a laptop) for `GEMINI_API_KEY`, `TAVILY_API_KEY`, database passwords; separate keys per environment; Gemini key restricted to the API and quota-capped; written rotation procedure (create new → deploy → verify → revoke old) with a calendar reminder; no secret in the mobile bundle (`EXPO_PUBLIC_*` is public). The OIDC design adds **no** server secret (public client + JWKS). `Authorization` headers, tokens, refresh tokens and cookies are never logged (add a log-hygiene test like the existing ones).

### Least-privilege PostgreSQL roles

| Role | Privileges | Used by |
|---|---|---|
| `avx_migrator` | DDL on the app schema; may `CREATE EXTENSION vector` (or an admin pre-creates it) | `python -m app.db.migrate` only, run manually |
| `avx_app` | `SELECT, INSERT, UPDATE, DELETE` on `rag_*`, `users`, `audit_events`, `legacy_scope_claims`; `USAGE` on sequences; no DDL, no superuser, no `CREATE` | the running backend (replaces today's `postgres` superuser) |
| `avx_backup` | read-only (`pg_read_all_data` or per-table `SELECT`) | `pg_dump` |
| (optional) `avx_audit_reader` | `SELECT` on `audit_events` | reviewers |

Database reachable only from the backend host/network; TLS to the database if it is not on the same host. Role creation is a persistent-resource change and needs approval when implemented.

### CORS

Native apps ignore CORS; set `CORS_ORIGINS` to an explicit list of real web origins (empty if there are none), never `*`; restrict `allow_headers` to `Authorization, Content-Type`; add `DELETE` if a web client is ever supported (current `allow_methods` is GET/POST only); no `allow_credentials` with wildcards. Remove `X-Document-Scope` from the allowed/exposed headers after cutover.

### Audit logging (no sensitive content)

Record who/what/when/outcome: `user_id`, `action` (`login_first_seen`, `document.upload|decide|reindex|ask|delete`, `account.delete`, `legacy.claim`, `auth.failure` with reason code), `resource_id`, `request_id`, outcome, timestamp, hashed or truncated IP. Never tokens, headers, prompts, questions, filenames if sensitive, or document text. Auth failures are logged with a reason **code** only (expired, bad signature, wrong audience), never the token. Retention proposal: 90 days (decision D7).

### Account deletion and retention expectations

- `DELETE /api/account`: mark `deletion_requested_at` (blocks new work), delete all the user's documents (existing cascade removes pages, chunks, embeddings), anonymise `rag_document_events`/`audit_events` (null `user_id`, keep codes), delete the `users` row, and ask the provider to delete the identity (provider API or documented manual step).
- **Backups:** deleted data persists in backups until they expire; state the backup retention in the privacy notice and prefer short retention (decision D7). A restore must re-apply pending deletions (keep a deletion ledger of user IDs or restore into a scratch database and purge before use).
- Data sent to Gemini/Tavily is governed by those providers' terms: document it for users; this design does not change it.
- Retention default proposed: documents kept until the user deletes them; `needs_review` and `failed` documents auto-expire after N days (decision D7).

### Liveness/readiness for monitoring

`/health` and `/api/ready` stay unauthenticated so load balancers and uptime monitors work, but the public form returns only `status` (and `version` if acceptable). Provider-configuration flags, embedding model/dimensions and the specific database state (`not_migrated`, `unavailable`) move behind authentication or onto an internal-only listener. The mobile Settings diagnostics keep working: it calls `/health` before sign-in (minimal) and the detailed fields after sign-in. Note this changes the shape the app currently validates (`validateHealth` requires `providers`): a coordinated mobile change.

## 5. Mobile authentication flow (proposal)

1. **Gate:** on launch the app checks secure storage for a refresh token. None → sign-in screen. Settings (Backend URL) stays reachable pre-login so connectivity can still be fixed.
2. **Sign in:** Authorization Code + **PKCE (S256)** with a random `state` and `nonce`, in the **system browser** (Custom Tabs on Android) through `expo-auth-session` + `expo-web-browser`: never an embedded WebView, never the implicit flow, never a password typed into the app. Redirect URI exact-match registered with the provider, using the app's custom scheme (`agentvisionx://…`). Expo Go cannot use an app's own scheme for production-style redirects, so real sign-in testing will likely need a **development build** rather than Expo Go: verify against current Expo and provider docs before committing to a plan (decision D4 and a spike task).
3. **Tokens:** access token kept **in memory only**; refresh token in `expo-secure-store` (Android Keystore-backed), **not** AsyncStorage. No tokens in logs, navigation params or crash reports.
4. **Calls:** `services/api.ts` attaches `Authorization: Bearer <access>`; the `X-Document-Scope` header is dropped after cutover.
5. **Refresh:** single-flight refresh (one refresh at a time; concurrent requests wait) shortly before expiry or on `401 auth_invalid`; retry the original request once; refresh-token **rotation** (provider setting) with reuse detection; if refresh fails → clear tokens → sign-in screen with the reason (not "Something went wrong").
6. **Logout:** call the provider's revocation endpoint, clear secure store and in-memory token, clear cached document list, and **clear or re-key local conversation history** (today it is one unscoped AsyncStorage blob: on a shared device a second user would see the first user's chats; decision D5).
7. **Account recovery/revocation:** password reset, MFA and email verification are provider flows. Revoking a user = disable at the provider (blocks new tokens) **and** `users.disabled_at` (blocks existing access tokens until they expire, which is why they are short-lived).
8. **Legacy claim (L2):** after first sign-in, if a legacy scope key exists on the device, call the claim endpoint once, then delete the key.
9. **Offline/unreachable:** a valid refresh token keeps the user "signed in" locally; calls fail with the existing connectivity messages, not a forced logout.
10. New mobile dependencies (`expo-auth-session`, `expo-web-browser`, `expo-secure-store`, and `expo-crypto` already present) require approval and an Expo SDK 57 compatibility check at implementation time. Nothing is installed now.

## 6. Threat model

Assets: user documents and embeddings; chat/question text; provider API keys and quota; user identities/tokens; audit log; backups. Trust boundaries: phone ↔ proxy (internet), proxy ↔ backend, backend ↔ PostgreSQL, backend ↔ Gemini/Tavily/IdP.

| # | Threat | Today | Mitigation in this design | Residual / test |
|---|---|---|---|---|
| T1 | Anyone reaching the port uses chat/research (cost abuse, data access) | Open | Auth on all non-public routes, per-user limits and spend caps, proxy limits | Rate-limit and quota tests; NOT TESTED |
| T2 | Forged or spoofed identity (scope header) | Caller picks scope | Identity only from a verified token; header removed | Test that the header is ignored when `AUTH_MODE=oidc` |
| T3 | JWT attacks: `alg=none`, HS/RS confusion, wrong `iss`/`aud`, expired, tampered, unknown `kid`, token for another API | n/a | Algorithm allow-list, strict `iss`/`aud`/`exp`/`nbf`, `kid` lookup with bounded refetch | Unit test per case |
| T4 | IDOR: guessing document IDs / cross-user access to documents, chunks, passages | Scope-filtered SQL (opaque) | `owner_user_id` in every query; 404 for foreign and missing; optional RLS | Cross-user suite on every route and on retrieval; static check that every store method takes the owner |
| T5 | Cross-user leakage through RAG (passages from another user's document in an answer, or via prompt injection) | Search filtered by owner + selected IDs | Isolation enforced in SQL, not by the model; injection cannot change the SQL | Test with two users and injection text in a document |
| T6 | Stolen or lost phone | Scope key in AsyncStorage | Refresh token in Keystore-backed storage, short access tokens, provider-side revocation, device screen lock is the user's control | Document the limitation; revocation test with the provider |
| T7 | OAuth interception/CSRF/open redirect | n/a | PKCE S256, `state`, `nonce`, exact-match redirect URIs, system browser, no implicit flow | Spike + manual device test; NOT TESTED |
| T8 | Token or secret leakage via logs, crash reports, backups | Logs already content-free | Never log `Authorization`/tokens; log-hygiene test; backups encrypted | Extend `test_operational_logging`-style tests |
| T9 | IdP/JWKS outage or poisoning | n/a | HTTPS-only JWKS, pinned issuer, cached keys with hard max age, fail closed (`503`), alert | Test with a fake JWKS going down |
| T10 | Disabled/deleted user keeps access until token expiry; in-flight indexing writes after deletion | n/a | Short TTL + `disabled_at` check per request; job re-check before writing | Race test (delete during indexing) |
| T11 | DoS via expensive endpoints (Presidio, embeddings, large uploads, unbounded chunked bodies) | Size caps, `411` for chunked uploads | Rate limits, quotas, proxy timeouts and size caps, per-IP pre-auth limits | Load test: NOT TESTED |
| T12 | Spoofed `X-Forwarded-For` defeats IP limits and audit | n/a | Trusted-proxy allow-list, not `*` | Config test |
| T13 | Excess database privilege (superuser app role) turns any SQL injection into total compromise | App uses `postgres` | `avx_app` least privilege; parameterised queries (already used) | Role privilege test |
| T14 | Information disclosure via `/health`, `/docs`, verbose errors | Provider flags and API map exposed | Minimal public health, docs off, generic auth errors | Test public response shape |
| T15 | Legacy claim abuse (brute force/replay of scope keys) | n/a | 256-bit keys (infeasible to guess), one-time atomic claim, rate limit, audit | Test double-claim and wrong key |
| T16 | Provider-side data exposure (Gemini/Tavily receive text) | Documented | Unchanged; privacy review gate stays; disclose | Out of scope for auth |
| T17 | Supply chain (new auth libraries) | n/a | Pin exact versions, review, vulnerability scan before release | Process, not a test |
| T18 | Shared device exposes previous user's local chat history | Unscoped AsyncStorage | Clear or key by user on logout | Mobile service test |
| T19 | Backup contains deleted users' data | n/a | Short retention, deletion ledger, encrypted backups | Policy decision D7 |

## 7. Phased migration with rollback

Every phase starts from a fresh verified backup (and, from Phase 4 on, a restore rehearsal that includes **real rows**, which has not been done yet). No phase deletes data without separate approval.

| Phase | Work | Exit criteria | Rollback |
|---|---|---|---|
| **0 Decisions** | Settle D1–D7 below; choose vendor; register a *development* tenant (approval needed) | Written decisions | none needed |
| **1 Schema (additive)** | Migration `003`: `users`, `audit_events`, nullable `owner_user_id` columns, indexes (and `legacy_scope_claims` if L2) | Migration passes on scratch DB (`avx_restore_test` or a fresh scratch) and on `avx_test`; existing 548 tests still pass; app unaffected | Columns/tables are unused: leave them, or drop them; backup remains |
| **2 Auth module** | `current_user` dependency, JWKS validation, `AUTH_MODE` flag defaulting to the current behaviour; JIT user creation; auth tests with a fake IdP | Unit tests for every token-failure case; no route behaviour change yet | Flag back to `dev_header` |
| **3 Enforce on every route** | Apply the matrix, owner from `user.id`, 404 rules, rate limits, public-endpoint trimming, docs disabled, route-guard test | Cross-user suite green on real pgvector; guard test green; log-hygiene tests green | Flag back to `dev_header` (code remains) |
| **4 Legacy data** | If rows exist: L2 claim endpoint (or approved L3/L4); else record "0 rows at cutover" | Row counts: `owner_user_id IS NULL` = 0 or consciously accepted; backup + restore rehearsal with real rows done | Restore from the pre-migration dump into a scratch DB, verify, then switch (BACKUP_RESTORE §5) |
| **5 Mobile** | Sign-in screen, secure storage, refresh single-flight, logout, scope-header removal, history re-keying; update `validateHealth` and tests | Mobile service tests; TypeScript; Android export; **device sign-in test: NOT TESTED until a person does it** | Ship previous app build; backend keeps `dev_header` until all clients updated (a compatibility window) |
| **6 Hardening** | Least-privilege roles, proxy/TLS, trusted-proxy config, secret manager, CORS, optional RLS, alerts | Deployment checklist in DEPLOYMENT_BLOCKERS.md ticked with evidence | Revert role/DSN config; roles are additive |
| **7 Cutover & cleanup** | `AUTH_MODE=oidc` only; remove `X-Document-Scope` code; later migration to `NOT NULL owner_user_id` and drop `owner_scope` (separately approved, with backup) | Verified in staging first | Re-enable the flag only in development; data restore per Phase 4 |

### Breaking changes and migration risks (complete list)

1. Every client must send `Authorization: Bearer …`; old app builds stop working for documents (and for chat once enforced). A compatibility window with `dev_header` is possible only in non-public environments.
2. `X-Document-Scope` and `owner_scope` semantics are removed; the ~548 existing backend tests (fixtures, e2e, contract tests) and the 33 mobile tests assume the header: they need new fixtures.
3. `/health` and `/api/ready` response shapes shrink publicly; the mobile `validateHealth`/Settings screen depends on `providers` and `database`.
4. New configuration (`OIDC_*`, `AUTH_MODE`, `ENVIRONMENT`), new dependencies (backend JWT library; mobile `expo-auth-session`, `expo-web-browser`, `expo-secure-store`), and probably a development build instead of Expo Go.
5. Legacy documents become unreachable unless claimed or mapped (L2/L3) or are discarded (L4).
6. DB role split changes `DATABASE_URL` and how migrations are run (migrator vs app role); `CREATE EXTENSION` needs elevated rights.
7. Users lose access to documents if they cannot sign in; account recovery depends on the provider.
8. Provider dependency: IdP outage blocks new sign-ins and (after cache expiry) API calls; token TTL trades revocation speed against load.
9. The test-database safety guard (`tests/pg_guard.py`) and the `avx_restore_test` scratch database are unaffected, but the migration `003` must be tested on a scratch database first (not on `agentvision`, not on `avx_test`'s only copy of anything valuable).
10. Local conversation history behaviour changes (clear or per-user).

## 8. Test plan

**Backend unit (offline, fake IdP with a test key pair and in-memory JWKS):** valid token; expired; not-yet-valid; wrong `iss`; wrong `aud`; `alg=none`; HS256 signed with the public key; tampered payload; unknown `kid` then rotated JWKS; JWKS endpoint down (cached → serve, past max age → `503`); missing `sub`; refresh/ID token presented as access token; disabled user → `403`; JIT user creation is idempotent and race-safe (two concurrent first requests).

**Route guard (static):** iterate `app.routes`; fail unless every route is in the explicit public allow-list or depends on `current_user`; fail if a store method signature lacks an owner parameter.

**Cross-user isolation (real pgvector, two users A and B, plus an unauthenticated caller), for *every* document route:** B cannot get/list/decide/reindex/ask/delete A's document (always the same `404` as a nonexistent ID, same body shape); B's `document_ids` containing A's ID in `ask` → `404` and **zero** passages of A in any response; retrieval SQL returns none of A's chunks to B even with an identical embedding; B cannot influence A's rows through the lease (`claim_indexing`) or `recover_stale`; a document containing prompt-injection text cannot cause cross-user retrieval; delete by A then B asks for it → `404`; upload as A then list as B → empty. Header `X-Document-Scope` supplied alongside a token is ignored.

**Authorization state tests:** delete-during-indexing race (nothing written after deletion); account deletion removes pages/chunks/embeddings and anonymises events; legacy claim: wrong key, double claim, claim by a second user → rejected.

**Protections:** rate limits per user and per IP (including `Retry-After`), quotas, upload size, `411` retained, public endpoints return no provider/database detail, `/docs` is `404` in production mode, CORS rejects unknown origins, startup refuses `disabled`/`dev_header` outside development, `--forwarded-allow-ips` honoured.

**Log hygiene:** with debug logging, no `Authorization` value, token, refresh token, JWKS body or document text appears in logs or error bodies.

**Mobile (service-level, plain Node as today):** token attached; single-flight refresh under concurrent 401s; refresh failure → signed-out state; logout clears secure store, memory token, document cache and history; scope header no longer sent; PKCE `state`/`nonce` verification logic.

**Manual, on a physical device (all NOT TESTED today):** sign-in via system browser and redirect back; token survives app restart; refresh after expiry; logout and re-login; revoked/disabled user is blocked; airplane-mode behaviour; two accounts on one phone do not see each other's chats or documents; TalkBack on the sign-in screen.

**Operational:** restore rehearsal with real rows before Phase 4; load test the rate limits; dependency vulnerability scan; external security review before any public launch.

## 9. Decisions: status after the owner's review (see the Decision record at the top)

D1-D8 are recorded above. **Still requiring your approval before Phase 8.18 or any implementation:**

| ID | Open decision | Recommended default |
|---|---|---|
| **F1** | **Final identity provider** (Auth0 vs Amazon Cognito vs another) | Auth0, conditional on the device spike; Cognito Essentials as fallback |
| **F2** | **Approve the spike**: throwaway branch/copy, install `react-native-auth0` (or `expo-auth-session` + `expo-secure-store`), register a *development* tenant/API in the chosen provider, build an Expo development build, test on a real Android phone. (Needs: installing packages, creating a provider tenant/account, `expo prebuild`; none done yet.) | Yes, in a separate branch/copy, never against the real database |
| **F3** | **Android `applicationId`** (`android.package`, lowercase) and whether iOS is ever in scope | Choose a stable reverse-domain name you control |
| **F4** | **Redirect strategy**: custom scheme `agentvisionx` for development only; Android App Links before any release | As stated |
| **F5** | **Hosting direction** (VPS+Compose vs Fly.io vs Railway vs app host + Neon/managed Postgres vs Render), to be chosen at the hardening phase; measure backend memory first | No choice needed while local-only |
| **D5a** | **Existing unscoped local chat history on a device at first sign-in**: offer "keep these chats for this account" once (user chooses), or clear. Never auto-assign silently | Offer once, explicit user choice |
| **D7a** | Whether a legal/privacy regime applies and whether the ~4-week backup tail after account deletion is acceptable | Needs your judgement/legal advice |
| **L-gate** | At cutover: repeat the read-only legacy-table check. If any row exists, stop and request a separate L2 approval | As decided in D3 |

Until these are settled and implemented and tested, the project remains a development-stage MVP for a trusted machine.
