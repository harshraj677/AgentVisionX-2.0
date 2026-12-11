# 02. Backend test results

Date 2026-12-11. Windows 11 (10.0.26300), Intel Core Ultra 5 125H, 15.4 GB, Python 3.13.7, Tesseract 5.4.0,
PostgreSQL 17 + pgvector in a disposable container. Providers, search, embeddings and sign-in are **test doubles** unless
stated. Run from `backend/`.

| Suite | Command | Total | Passed | Failed | Errors | Skipped | Duration |
|---|---|---|---|---|---|---|---|
| Baseline, before any change | `python -m pytest -q -p no:cacheprovider -rs` | 1,741 | 1,705 | 0 | 0 | 36 | 234.5 s |
| Baseline, real PostgreSQL | `TEST_DATABASE_URL=<disposable> python -m pytest -q -m real_postgres` | 32 | 32 | 0 | 0 | 0 | 44.5 s |
| **Final** | same as the first row | 1,756 | 1,720 | 0 | 0 | 36 | 128.2 s |
| **Final, real PostgreSQL** | same as the second row | 32 | 32 | 0 | 0 | 0 | 33.9 s |

The 15 extra tests are `tests/test_audit_regressions.py`. Output: `evidence/baseline_backend.txt`, `final_backend.txt`,
`final_postgres.txt` and the matching `*_junit.xml`.

Skipped: 32 need `TEST_DATABASE_URL` (run separately above); 4 need `RUN_REAL_PROVIDER_TESTS=1` and were **not** run. The
real-provider work in report 08 used the audit's own harness with call limits.

## By area (final run)

| Area | Test files | Tests |
|---|---|---|
| Privacy and response privacy | privacy*, response_privacy*, bank_account, ifsc_upi, history_privacy | 854 |
| Agents, research, optimiser | agents_*, research_*, classifier, optimizer, optimize_api | 229 |
| Documents and OCR | documents_*, document_intelligence_api, ocr_real, pg_guard, db_safety, cross_page | 223 |
| Auth, hardening, API, contracts | auth, hardening, api, web_support, mobile_contract | 173 |
| Providers and routing | router, routing_api, multi_provider, gemini_provider | 132 |
| Executions, history, usage | executions_*, history, usage, execution_metrics, phase4, operational_logging | 130 |
| Audit regressions | audit_regressions | 15 |
| **Total collected** | | **1,756** |

## Failures found

None in the existing suite on this machine. Every defect in report 15 was found by the audit's own scenarios, which means
the existing tests did not cover them. The paper reports one failing OCR timing test from an earlier run; its cause was
BUG-004.
