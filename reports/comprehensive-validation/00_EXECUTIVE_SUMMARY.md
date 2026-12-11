# 00. Executive summary

AgentVision X audit, 2026-12-11, base commit `e6e555b`, one Windows 11 laptop.

**Verdict:** the core platform works, including with real Gemini and Tavily. It is **not** fully validated: four tests fail
on open findings, mobile was never run on a device, four AI providers were never contacted, and nothing was deployed.

## Test totals (`18_COMPLETE_TEST_CASE_MATRIX.csv`)

| Total rows | Pass | Fail | Skipped | Blocked | Not tested |
|---|---|---|---|---|---|
| 2,111 | 2,080 | 4 | 4 | 10 | 13 |

A "row" is one automated test or one audit scenario. Most of them replace the AI provider with a test double.

| Final regression | Result |
|---|---|
| Backend | 1,720 passed, 36 skipped; 32 of the skipped then passed on real PostgreSQL |
| Web | 99 passed; type check and build clean |
| Mobile | 101 passed; type check and Android bundle clean |
| Audit scenarios | 108 passed, 2 failed |
| Browser (Edge) | 15 passed, 2 failed |

## Real versus simulated

- **Real providers:** 80 Gemini calls (77 answered, 3 rejected on purpose), 10 embedding requests, 3 Tavily searches. They
  cover 30 routing queries (27 correct on both flags), 8 complete multi-agent runs (5.5–26.3 s), document questions and
  error handling.
- **Simulated:** all other agent, failover, cost, security, load and browser tests.

## Defects

Nine defects found, **eight fixed**, with 15 regression tests (report 15). The most important:

- a rejected API key later sent requests to a backup provider without saying so;
- personal data deep in a long answer reached the evaluation judge;
- saving history limited the server to about 2 runs per second; now about 10 with a stand-in model;
- a redeploy would have erased run history, usage and provider settings.

**Open:** BUG-007 (a document passage is removed when one sentence looks like an instruction), privacy false positives on
technology names (F-01), and four smaller findings (report 17).

## Measured quality

| Measure | Value | Basis |
|---|---|---|
| Privacy detection, repository set | precision 95.2%, recall 77.3% | 376 texts written alongside the rules |
| Privacy detection, independent set | precision 80.6%, recall 80.6% | 66 texts, one author |
| Routing | 90% (offline fallback rules 70%) | 30 queries, one annotator |

## Paper

Its simulated experiments reproduce. Six corrections are needed before submission: the overhead figure assumes in-memory
history; the test counts are out of date; two statements about fallback and one about page text are not exact; the privacy
precision needs the weaker independent figure beside it (report 16).

## Next actions

1. Decide BUG-007 and F-01 (options in report 17).
2. Review the changes, then commit. Before the next deployment, copy `/srv/data` out of any running container you care about.
3. Test the mobile app on a phone with `docs/DEVICE_VERIFICATION.md`, and sign in with real Auth0.
4. Apply the paper corrections.
5. Only if you want them validated: add keys for other providers.

## Reports

01 inventory · 02 backend · 03 web · 04 mobile · 05 agents · 06 tracing · 07 privacy and security · 08 real providers ·
09 tokens and cost · 10 failover · 11 documents and OCR · 12 Playground and screens · 13 performance · 14 baseline ·
15 bugs · 16 paper · 17 limitations · 18 test matrix · 19 raw data · 20 how to reproduce.
