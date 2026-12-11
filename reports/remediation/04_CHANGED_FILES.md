# Files changed in this cycle

All uncommitted. The audit's earlier fixes are also still uncommitted, so `git status` lists more than this.

| File | Change |
|---|---|
| `backend/app/research/sources.py` | sentence-level isolation for documents (web-search filtering unchanged) |
| `backend/app/documents/grounding.py` | uses it; counts and security log |
| `backend/app/services/document_service.py` | audit record of isolated sentences |
| `backend/app/agents/orchestrator.py` | run warning |
| `backend/app/services/privacy_service.py` | technical-name exception for person findings |
| `backend/app/privacy/technical_terms.py` | new: the allowlist |
| `backend/app/api/cost.py` | "unknown" budget state (an existing value) |
| `backend/app/history/store.py` | recovery of interrupted runs; a closing event may replace a stored one |
| `backend/app/executions/trace.py` | recorder can resume a stored run |
| `backend/app/main.py` | recovery at startup |
| `backend/tests/test_remediation.py` | new: 37 tests |
| `web/src/lib/api.ts`, `web/src/lib/chat.tsx` | redaction call and state |
| `web/src/app/chat/page.tsx`, `web/src/components/chat-composer.tsx` | redaction dialog |
| `web/src/components/run.tsx` | document warning |
| `web/src/components/cost.tsx`, `web/src/components/intelligence-tabs.tsx` | unknown-budget wording and colour |
| `web/src/app/icon.svg` | new: icon |
| `web/tests/remediation.test.tsx` | new: 4 tests |
| `reports/remediation/` | new: these reports, evidence, scripts |
| `reports/comprehensive-validation/harness/` | scripts accept another output folder; new browser cases; matrix reads real-provider and privacy results |

No dependency, database schema or API route changed. The user data files `backend/data/*.db` have the same checksums as
at the start.
