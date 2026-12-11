# 15. Defects, fixes and regression

Date 2026-12-11. Base commit `e6e555b` (branch `main`). **Nothing was committed or pushed.** No database migration was
needed or run.

## Summary

Nine defects were given a BUG number; eight are fixed and one is open. Five further findings are open (report 17).

| ID | Severity | Defect | Status |
|---|---|---|---|
| BUG-001 | High | After one rejected key or exhausted quota, **later requests silently went to a backup provider** | fixed |
| BUG-002 | Medium | The Providers page and the Cost report priced the same call differently (0.006 vs 0.036) | fixed |
| BUG-003 | Medium | A confirmed privacy warning was lost in evaluation runs, so those cases always failed | fixed |
| BUG-004 | Low | The per-page OCR time limit could be overrun | fixed |
| BUG-005 | High | The evaluation judge privacy-scanned only the start of a long prompt; personal data further down went to the model | fixed |
| BUG-006 | Low | Scoring one execution spends a model call but used the cheap rate-limit budget | fixed |
| BUG-007 | High | One instruction-like sentence in a document removes the whole passage around it, so answers are wrong | **open: your decision** |
| BUG-008 | High | Saving run history added about 300 ms per run and capped throughput at about 2 runs per second (Windows) | fixed |
| BUG-009 | High | The deployment kept history, usage and provider settings inside the replaceable container: lost on every redeploy | fixed |

## What changed, file by file

| File | Reason | Bug |
|---|---|---|
| `backend/app/router/availability.py` | remember which failures need a person to act | 001 |
| `backend/app/router/router.py` | report that failure instead of choosing a backup | 001 |
| `backend/app/api/providers.py` | use the same cost function as the Cost report | 002 |
| `backend/app/schemas/evaluation.py` | accept `privacy_ack` on an evaluation run | 003 |
| `backend/app/api/evaluations.py` | check every case for privacy before the run starts | 003 |
| `backend/app/services/evaluation_service.py` | pass the acknowledgement on; scan the whole judge prompt | 003, 005 |
| `web/src/lib/lab.ts` | send `privacy_ack` | 003 |
| `web/src/app/evaluations/page.tsx` | show the warning with a continue button | 003 |
| `backend/app/documents/ocr.py` | bound the wait by the remaining deadline | 004 |
| `backend/app/core/hardening.py` | count execution scoring as an expensive request | 006 |
| `backend/app/history/store.py` | write-ahead logging for run recording; user-saved data still synced | 008 |
| `deploy/docker-compose.yml` | named volume `appdata` for `/srv/data` | 009 |
| `backend/Dockerfile` | create `/srv/data` owned by the app user | 009 |
| `docs/OBSERVABILITY.md` | describe the volume and how to copy the database | 008, 009 |
| `backend/tests/test_audit_regressions.py` (new) | 15 regression tests | 001–006, 008, 009 |
| `reports/comprehensive-validation/` (new) | this audit: reports, harness, evidence | |

## Evidence per fix

| Bug | Seen failing before the fix | Passing after |
|---|---|---|
| 001–006 | yes: 9 of the 13 tests then written failed (the other 4 check behaviour that must not change) — `evidence/regressions_before_fix.txt` | `evidence/regressions_after_fix.txt`, final backend run |
| 008 | by measurement: 300 ms vs 7.5 ms per run (`evidence/history_write_before.json`). Its test was added with the fix and not run against the old code | final backend run; `evidence/server_tests.json` |
| 009 | by container: without a volume a new container has no saved data (`evidence/docker_volume_check.txt`). Its test reads the two files and was not run against the old ones | final backend run; same container check with a volume |

## Final regression

| Suite | Result |
|---|---|
| Backend | 1,720 passed, 36 skipped (32 of those run next row) |
| Backend on real PostgreSQL | 32 passed |
| Web tests, type check, production build | 99 passed; both clean |
| Mobile tests, type check, Android bundle | 101 passed; both clean |
| Backend container image | builds |
| Audit scenarios | 108 passed, 2 failed (COST-09 and SEC-17, both open findings) |
| Browser (Edge) | 15 passed, 2 failed (WEB-01 and WEB-17, both open findings) |

The first final web run had 2 timeouts while the backend suite ran at the same time
(`evidence/final_web_first_attempt_timeouts.txt`). Three runs on their own each passed 99/99. Classed as environment.

## Behaviour changes to know about

- A rejected key or exhausted quota now keeps returning that error, instead of working through the backup, until fixed or
  the provider is turned off.
- An evaluation with a flagged question now asks for confirmation before it starts.
- After a power cut (not a program crash) the last few events of a run may be missing from history.
- The next deployment creates a new `appdata` volume. Data already inside a running old container is **not** moved into it;
  copy `/srv/data` out first if it matters. The volume is not part of the database backup.
