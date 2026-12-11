# AgentVision X: remediation cycle, 2026-12-11

Baseline: `reports/comprehensive-validation/` (audit of the same day, left as it was). Code: `main` at `e6e555b` plus
uncommitted changes. Nothing was committed, pushed or deployed.

**The project is not fully validated.** 10 checks are blocked and 13 were not tested (see 06).

## Counts (`18_COMPLETE_TEST_CASE_MATRIX.csv`)

| | PASS | FAIL | SKIPPED | BLOCKED | NOT TESTED | Rows |
|---|---|---|---|---|---|---|
| Baseline | 2,080 | 4 | 4 | 10 | 13 | 2,111 |
| Now | 2,186 | 5 | 0 | 10 | 13 | 2,214 |

The four baseline failures now pass. The five failures are in checks added in this cycle (01).

## Requested items

| Item | Result |
|---|---|
| BUG-007 instruction-like text in documents | Fixed for recognised wording. Unrecognised wording still reaches the model |
| F-01 technology names flagged as people | Fixed for listed names: 0 of 34 technical questions flagged (was 10) |
| F-02 site icon | Fixed |
| F-03 chat redaction control | Fixed (web; the mobile app already had one) |
| F-04 budget "ok" with unpriced calls | Fixed: reads "unknown" |
| F-05 crashed runs stay "running" | Fixed: closed as failed when the server next starts |
| Paper corrections | Written in 05; the paper itself was not edited |

Files: 01 test results, 02 defects, 03 real versus simulated, 04 changed files, 05 paper, 06 risks and next steps,
18 matrix, 19 raw data.
