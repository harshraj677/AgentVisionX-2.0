# 05. Agent orchestration

Date 2026-12-11. `harness/test_audit_orchestration.py`: the real router, planner, scheduler, agents and privacy gate with a
**scripted model and search**. Real-model behaviour is in report 08.

## Results (25 agent scenarios, all pass)

| Area | Verified |
|---|---|
| Selection | writing only; +analysis; search+research; all five; short, long and user-restricted requests |
| Order and parallelism | research and an independent analysis overlap; writing starts after both |
| Shared context | writing's prompt holds both outputs; follow-up history reaches router and writer |
| Invalid input | empty, whitespace-only and over-length queries are refused with **no model call** |
| Failure | timeout, rate limit and bad request in an optional agent: bounded attempts (≤2), run completes marked degraded and names the agent. In a required agent: run fails, writing is skipped, nothing is made up |
| Hung agent | ended by the agent timeout (`agent_timeout`) |
| Search failure | run fails with `search_error` |
| Quality | one revision at most by default; an unresolved rejection is disclosed |
| Citations | a reference to a nonexistent source is removed and the draft is not approved |
| Cancellation | unfinished work cancelled; no later model call |
| Concurrency | 12 simultaneous runs keep separate queries, events and token totals; the active-run limit returns 429 |

Test IDs AGT-01 to AGT-25 in `18_COMPLETE_TEST_CASE_MATRIX.csv`; actual values in `evidence/audit_cases.json`.

## Design rule worth knowing

Analysis is **required** when it is the only thing writing depends on, and **optional** only when research also ran. So the
same analysis failure ends one run and merely degrades another. This is deliberate in `app/agents/planner.py`. The audit's
first version of these tests assumed otherwise and was corrected.

## Routing quality

On the 30-query labelled set the live Gemini router got both flags right on 27 (90%) and the offline fallback rules on 21
(70%). See report 08 for the method and its limits. The rules add analysis to nearly every simple question.

## Not tested

Quality of the answers against ground truth; agents other than the fixed five (none exist); behaviour with a real model under
rate limiting.
