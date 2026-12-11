# 12. Prompt Playground and application screens

Date 2026-12-11. `harness/test_audit_features.py` (API, scripted model) and `harness/browser_tests.py` (built web app,
stand-in model). **No real model was used for these features.**

## Prompt Playground

| ID | Scenario | Result |
|---|---|---|
| PLY-01 | create, add a version, run both | two versions; each run lists its version, tokens, agents and response |
| PLY-02 | invalid model option | 422, nothing stored |
| PLY-03 | unknown option field | 422, nothing stored |
| PLY-04 | secret in the prompt text | blocked, nothing stored |
| WEB-10 | the same flow in the browser | pass |

## Other screens

| Screen | Evidence | Result |
|---|---|---|
| Chat | WEB-02, 03, 05, 08, 09, 12, 16, 17 | works; privacy false positives (F-01) and no redact action (F-03) |
| History (conversations) | WEB-03 | kept in the browser only, as the screen says |
| Execution details, Replay, Export | WEB-02, 06, 07 | pass |
| Activity, Agents | API-01, WEB-01, WEB-14 | load and fit; figures include the test runs |
| Evaluations | EVL-01, WEB-11 | pass after BUG-003 |
| Analytics, Performance | API-01, WEB-01, WEB-14 | load; chart values not checked one by one |
| Usage and cost | WEB-13, report 09 | token total matches the server; cost only with a price |
| Settings, provider configuration | existing `providers.test.tsx`, SEC cases | admin-only enforced by the server; keys never returned. **No provider setting was changed** |
| Documents | WEB-12, report 11 | pass |

## Not tested

Quality of Playground outputs or of the model judge's scores; comparing two versions side by side in the browser; the
prompt optimiser's usefulness; any screen with a signed-in account.
