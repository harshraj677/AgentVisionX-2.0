# AgentVision X: Release Candidate Checklist

This is a checklist for a **controlled release candidate** (one developer machine, one or a few phones on the same Wi-Fi). Passing the automated tests does **not** make the application production-ready; see "Known limitations" at the end.

Status labels: **PASS** (checked, evidence given), **FAIL**, **BLOCKED** (cannot be checked yet, reason given), **NOT TESTED** (nobody has checked it). Tick the box only after you have done the check yourself; the "Status at Phase 8.15" column records what was actually verified on the development laptop on 2026-10-18.

## 1. Environment and secrets

| Check | How | Status at Phase 8.15 |
|---|---|---|
| `backend/.env` exists, is git-ignored and is not in the diff | `git check-ignore backend/.env`; `git status` shows no `.env` | PASS (ignored by `.gitignore`; not tracked) |
| `.env.example` has only placeholders | Review: all key/URL values empty or generic | PASS |
| `DATABASE_URL` points to the persistent database (`agentvision`), **never** `avx_test` | Compare name only; do not paste the URL anywhere | NOT TESTED (not printed by policy) |
| AI keys exist only in `backend/.env`; mobile `.env` holds only `EXPO_PUBLIC_API_URL` | Read `mobile/.env.example`; grep `mobile/` for `KEY` | PASS (`mobile/.env.example` has only the URL) |
| Logs contain no keys, URLs with credentials, prompts or document text | Automated log-hygiene tests + startup log review | PASS (automated tests, incl. new `test_operational_logging.py`); a manual log review on a real session is NOT TESTED |
| Python / Node versions match the README table | `python --version`, `node --version` | PASS (3.13.7, 22.19.0) |

## 2. Database, migrations and backups

| Check | How | Status |
|---|---|---|
| Pending migrations listed | `cd backend; .\.venv\Scripts\python.exe -m app.db.migrate --status` (changes nothing) | NOT TESTED against the real database in Phase 8.15 (deliberately not touched); fresh + upgrade paths pass on the disposable test database |
| Migrations applied in order (`001` then `002`) before starting the new backend | `python -m app.db.migrate` | PASS on the test database (automated); real database NOT TESTED in this phase |
| **Backup before any migration or upgrade** | Procedure in [BACKUP_RESTORE.md](BACKUP_RESTORE.md) (streams `pg_dump -Fc` to the host; prints no password) | Backup step PASS once in Phase 8.16 (valid `PGDMP` file, expected tables listed; the live database held 0 documents). **Restore rehearsal PASS for schema/migrations/pgvector** into scratch DB `avx_restore_test` on `avx-pg-test` (2026-10-18), but with 0 documents, so restoring real document data is **NOT TESTED**. Scheduled/automated backups: do not exist. |
| The documents database is a named volume bound to `127.0.0.1` | `docker inspect agentvision-pg` (ports, mounts) | NOT TESTED in this phase (`docker ps` showed `127.0.0.1:5432->5432/tcp`) |
| Docker disk space is sufficient | Docker Desktop settings / free space of its drive | NOT TESTED |

## 3. Automated suites and build (re-run before every release candidate)

| Check | Command (from the repo root) | Result at Phase 8.15 |
|---|---|---|
| Offline backend | `cd backend; .\.venv\Scripts\python.exe -m pytest -q` (no `TEST_DATABASE_URL`) | PASS: 517 passed, 31 skipped |
| Offline only, with a test DB configured | `pytest -q -m "not real_postgres"` | PASS: 517 passed, 31 deselected |
| Real PostgreSQL + pgvector | `docker start avx-pg-test`; `$env:TEST_DATABASE_URL="postgresql://postgres:pw@127.0.0.1:5433/avx_test"; pytest -q -m real_postgres` | PASS: 31 passed (PG 17 image `pgvector/pgvector:pg17`) |
| Whole backend with real DB | same env, `pytest -q` | PASS: 548 passed |
| Mobile service tests | `cd mobile; npm test` | PASS: 33 passed (service-level, **not** UI/component tests) |
| TypeScript | `npm run typecheck` | PASS (no errors) |
| Android bundle | `npx expo export --platform android --output-dir <outside repo>` | PASS (Hermes bundle produced) |
| Screen-level / component UI tests | none exist | NOT TESTED (no component test framework in the repo) |
| Lint / format | none configured | NOT TESTED |

## 4. Backend readiness

- [ ] Start: `cd backend; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000`
- [ ] Console shows one `startup version=… database=…` line (new in 8.15) with the expected states.
- [ ] `Invoke-RestMethod http://localhost:8000/health` → `status: ok`, `privacy.ready: true`, expected providers `true`.
- [ ] `Invoke-RestMethod http://localhost:8000/api/ready` → `{"status":"ok","database":"ok"}`.
- [ ] Stop the database container briefly (only on a test copy, never as part of a routine check) → `/api/ready` reports `unavailable`, and recovers by itself when it returns.

Status at Phase 8.15: the endpoints, the readiness values and the recovery after a database outage are covered by automated tests (PASS). A live uvicorn run against the real `agentvision` database was **not** performed in this phase (NOT TESTED).

## 5. Mobile backend URL

- [ ] `mobile/.env` `EXPO_PUBLIC_API_URL` matches the target (emulator `http://10.0.2.2:8000`, phone `http://<PC IP>:8000`).
- [ ] `npx expo start -c` after changing it.
- [ ] Settings → Backend URL → *Save & test* shows connected, and *Check connection* shows the documents database state.

Status: URL handling and normalisation are covered by service tests (PASS). The Settings screen itself: **NOT TESTED**.

## 6. Physical-device connectivity (all NOT TESTED so far)

- [ ] Phone and PC on the same Wi-Fi (not guest/isolated), mobile data off.
- [ ] Phone browser opens `http://<PC IP>:8000/health` and `/api/ready`.
- [ ] Windows Firewall allows inbound TCP 8000 on the Wi-Fi's network profile (Private).
- [ ] Expo Go opens the app and the Settings screen shows the backend as reachable.

Status: **NOT TESTED**. No physical phone has been used. Step-by-step list with synthetic test files: [DEVICE_VERIFICATION.md](DEVICE_VERIFICATION.md). Do not claim phone support until it is completed.

## 7. Document workflow (on the phone: NOT TESTED; backend behaviour: automated)

Walk through with a synthetic, non-sensitive PDF/TXT:

- [ ] Upload a TXT and a PDF.
- [ ] A document with an email/key stops at *Needs privacy review*; nothing indexed until you choose *Redact & index* (or *Index as-is* where allowed).
- [ ] Indexing reaches *Ready*.
- [ ] Ask a question the document answers → answer with `[D1]` references; tapping shows the passage, file name and page.
- [ ] Ask an unrelated question → "not enough evidence" message, no invented answer.
- [ ] Delete the document → it disappears from the list and Ask; asking for its ID returns not found.
- [ ] A second install / cleared app data cannot see the first one's documents (scope isolation).

Status: upload validation, privacy review, redaction, indexing, Ask, citations, insufficient evidence, scope isolation and deletion are covered by automated backend tests, including the real-database end-to-end suite (PASS; **embeddings and the answering model are mocked there**). A live run with a real Gemini key was done on the laptop in an earlier phase (manual, not repeated in 8.15). The same workflow driven through the mobile screens on a phone: **NOT TESTED**.

## 8. Error states, retries and offline behaviour

- [ ] Backend off → app shows "Cannot reach the backend" with a retry; no crash.
- [ ] Database off → documents show an unavailable message; chat still works; recovers without restarting the backend.
- [ ] Failed indexing (e.g. embeddings rate-limited) → *Failed* with a readable reason and *Retry indexing* works.
- [ ] Backend killed mid-indexing → after `INDEXING_STALE_SECONDS` the document shows *Indexing interrupted* and can be retried.
- [ ] Gemini key missing/invalid → clear `provider_not_configured` / `provider_auth_error` message.
- [ ] Airplane mode / Wi-Fi lost during an Ask → error with retry; nothing saved as an answer.

Status: backend error codes, retries, stale recovery and database outage/recovery are covered by automated tests (PASS). The on-screen messages are only type-checked and service-tested; **the screens under these conditions are NOT TESTED**. The app has **no offline mode**: everything except local conversation history needs the backend.

## 9. Known limitations (must stay true in any release note)

- Public/shared deployment is blocked by missing authentication, TLS and rate limiting: see [DEPLOYMENT_BLOCKERS.md](DEPLOYMENT_BLOCKERS.md).
- **No user accounts.** Documents are separated by a per-install bearer "scope key", which is **not authentication**. Anyone with that key, or anyone who can reach the backend and the database, can access that scope. Clearing app data loses access.
- Physical-phone testing and screen-level UI testing have **not** been done.
- The backend is a single process with a small connection pool, intended for one trusted machine/LAN. No TLS, rate limiting, authentication of API callers, metrics, tracing or alerting. Logs are console only.
- Privacy detection is heuristic and can miss sensitive data. `RAG_MIN_SIMILARITY` is uncalibrated.
- No OCR; PDF and UTF-8 TXT only. Stale-indexing recovery runs when documents are listed/fetched/retried (no background sweeper).
- Android release builds/standalone builds blocking `http://` traffic are untested; only Expo Go and `expo export` were considered.
- Backups and restore are not rehearsed. Gemini/Tavily quotas, costs and outages are outside the app's control.

## Sign-off

| Item | Done by | Date |
|---|---|---|
| Sections 1-3 re-run | | |
| Sections 4-8 on a physical phone | | |
| Backup taken and restore rehearsed | | |
