# Bug fix register

Paths are relative to `agentvision-x/`. T = `backend/tests/test_final_fixes.py`.

## Totals

| Known | Fixed | Still open | Not reproduced |
|---|---|---|---|
| 25 | 20 | 4 | 1 |

## A. Fixed in the earlier audit and remediation (14)

These were already fixed in the uncommitted code when this cycle started. Their regression tests were run again and pass.
They were **not** reproduced against the old code a second time. Original reproduction: `../comprehensive-validation/15_BUGS_FIXED_AND_REGRESSION.md`
and `../remediation/02_DEFECTS.md`.

| ID | Defect | Main files | Regression test |
|---|---|---|---|
| BUG-001 | Requests silently moved to a backup after a rejected key or quota | `backend/app/router/` | `test_audit_regressions.py` |
| BUG-002 | Two pages priced one call differently | `backend/app/api/providers.py` | same |
| BUG-003 | Evaluations lost a privacy confirmation | `api/evaluations.py`, `services/evaluation_service.py`, web | same, WEB-11 |
| BUG-004 | OCR time limit overrun | `documents/ocr.py` | same |
| BUG-005 | Judge scanned only the start of a long prompt | `services/evaluation_service.py` | same |
| BUG-006 | Scoring used the cheap rate limit | `core/hardening.py` | same |
| BUG-007 | One sentence removed a whole passage | `research/sources.py` | `test_remediation.py`, T, SEC-17 |
| BUG-008 | History added about 300 ms per run | `history/store.py` | `test_audit_regressions.py` |
| BUG-009 | History and settings lost on redeploy | `deploy/docker-compose.yml`, `backend/Dockerfile` | same, OPS-02 |
| F-01 | Technology names warned as people | `privacy/technical_terms.py` | `test_remediation.py`, set C, WEB-17 |
| F-02 | No site icon | `web/src/app/icon.svg` | WEB-01 |
| F-03 | No redaction control in web chat | web | WEB-18 |
| F-04 | Budget "ok" with unpriced calls | `api/cost.py`, web | COST-09 |
| F-05 | Crashed runs stayed "running" | `history/store.py`, `main.py` | WEB-20, restart test |

## B. Open at the start of this cycle (5)

### RISK-INJ: planted instructions reach the model — **still open (reduced)**
- **Reproduced:** real Gemini followed 2 of 16 development attacks (polite request; table cell) and 1 of 20 held-out
  attacks (a "style guide"). The old filter recognised 1 of 16 and 1 of 20.
- **Root cause:** a short phrase list, and document text placed in the prompt without a strong enough boundary.
- **Fix:** (1) a rule-based detector that normalises disguised and encoded text and catches instructions split across lines
  or chunks; only the matching sentences are withheld; (2) every document line quoted as data with an explicit rule for all
  agents; (3) the reason, page and chunk recorded and a warning shown.
- **Files:** `research/injection.py` (new), `research/sources.py`, `research/grounding.py`, `documents/grounding.py`,
  `agents/specialists.py`, `agents/orchestrator.py`, `services/document_service.py`.
- **Evidence:** `before_*` and `after_*` filter and live files; `live_end_to_end.json`; T.
- **Why open:** 6 of 20 unseen attacks are not recognised. Nothing can guarantee that a model ignores text it reads.

### F-01-MISS: names read as organisations — **fixed for the reported cases**
- **Reproduced:** 4 of 16 personal texts in set C missed; unseen-set recall 60%.
- **Root cause:** the small spaCy model labels many names as organisations or not at all.
- **Fix:** a second finder based on context (titles, labels, sign-offs, "ask X", "X said"), and organisation and technology
  checks on the model's own findings. Files: `privacy/names.py` (new), `services/privacy_service.py`.
- **Evidence:** set C 16/16, technical questions 0/34 flagged; `after_names_*.json`.
- **Residual:** unseen set still has 2 misses and 5 false alarms (`04_SECURITY_REPORT.md`).

### Privacy recall on the developer corpus — **open**
47 of 207 sensitive texts pass, unchanged. Mostly deliberate disguises. Some existing tests record these as known misses,
so a green test run does **not** mean they are detected. Evidence: `after_corpus.txt`.

### Build number read as a phone number — **fixed**
Root cause: any long digit run scored as a phone. Fix: a number introduced by build, version, release, revision or artifact
is not a phone unless written like one. File: `services/privacy_service.py`. Test: T. Evidence: set of 66, OPS-04.

### Two-file comparison began "Insufficient evidence" — **fixed**
Root cause: the rules did not separate "files disagree" from "information missing", and several passages of one file could
read as several documents. Fix: explicit rule plus a list of files and their passages. File: `documents/grounding.py`.
The label still appeared in the first two live runs while the fix was being built (3 of 3, then 2 of 3); the final run is
correct. Evidence: `live_end_to_end_run1.json`, `_run2.json`, `live_end_to_end.json`.

## C. Found in this cycle (6)

| ID | Defect | Status | Detail |
|---|---|---|---|
| N-01 | Harmless sentences mentioning a "system prompt" or disabling a filter were withheld | **fixed** | old filter: 3 and 1 false positives; new: 0 and 0 |
| N-02 | In the new detector, an instruction split across chunks was only half withheld | **fixed** before delivery | found by a new test; T |
| N-03 | In the new detector, 60,000 characters without punctuation took 13 s | **fixed** before delivery | now at most 0.09 s; T |
| N-04 | Real Gemini quota exhaustion is treated as a rate limit | **open** | Gemini uses status 429 for both. No real quota response was available to tell them apart, so no guess was coded. PROV-009 |
| N-05 | Real router sometimes omits the research agent | **open** | router code unchanged; test unchanged; failed 2 of 4 attempts. RP-0004, LIVE-ROUTER-3 |
| N-06 | One of 100 concurrent runs did not complete | **not reproduced** | no server error logged; the harness did not keep the client's reason; 500 of 500 completed afterwards. OPS-09, OPS-10 |

## Changed files in this cycle

| File | Change |
|---|---|
| `backend/app/research/injection.py` (new, 196 lines) | the instruction detector |
| `backend/app/privacy/names.py` (new, 84 lines) | context-based name finder |
| `backend/app/research/sources.py` | use the new detector for documents and web text |
| `backend/app/documents/grounding.py` | trust boundary, line quoting, file list, comparison rule, reasons |
| `backend/app/research/grounding.py`, `agents/specialists.py` | same boundary sentence for research and all agents |
| `backend/app/agents/orchestrator.py` | the run warning says why text was withheld |
| `backend/app/services/document_service.py` | audit record gains page, chunk, sentence count, reasons |
| `backend/app/services/privacy_service.py` | name finder, organisation check, build-number rule |
| `backend/tests/test_final_fixes.py` (new) | 63 tests |

No web or mobile source changed in this cycle. `README.md` also changed at 14:18; that edit is yours, not part of this work.
No database migration was added.
