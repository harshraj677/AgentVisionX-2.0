# AgentVision X: final bug fix and validation, 2026-12-11

## Verdict: partially validated

What could be run on this machine was run, and most of it passes. It is **not** fully validated and not shown to be
production-ready: no phone, no real Auth0 sign-in, no real call to OpenAI, Anthropic, xAI or DeepSeek, and no deployment.

Code: `main` at `e6e555b` plus uncommitted changes. Nothing was committed, pushed or deployed. No AWS resource was
created and no production database was touched.

## Counts (`09_FINAL_TEST_MATRIX.csv`)

| PASS | FAIL | SKIPPED | BLOCKED | NOT TESTED | Rows |
|---|---|---|---|---|---|
| 2,661 | 23 | 0 | 10 | 13 | 2,707 |

The rows mix unit tests, labelled-dataset examples and live checks, so a pass percentage would mean little. The 23
failures are listed in `02_COMPLETE_TEST_RESULTS.md`.

## Defects

25 known: **20 fixed, 4 still open, 1 seen once and not reproduced** (`01_BUG_FIX_REGISTER.md`).

## Critical findings

| Item | Result |
|---|---|
| Instructions planted in documents | Real Gemini followed 3 of 36 before this cycle and 0 of 36 after. The filter alone recognises 14 of 20 unseen attacks. **Reduced, not solved** |
| Personal names missed | The 4 reported misses are fixed. Unseen set: recall 60% to 93%, precision 86% to 85%. **2 misses and 5 false alarms remain** |
| Build number read as a phone number | Fixed |
| Two-file comparison labelled "Insufficient evidence" | Fixed in the final run (4 of 4 comparisons). It depends on the model, so it can recur |

## Open

1. Unrecognised injection wording still reaches the model.
2. The developer privacy corpus still passes 47 of 207 sensitive texts, mostly deliberate disguises.
3. A real Gemini quota exhaustion arrives as a rate limit, so the request goes to a backup provider (reported, not silent).
4. The real router sometimes leaves out the research agent (2 of 4 attempts at one test).
5. One of 100 runs did not complete in one load round; 500 further runs all completed. Cause unknown.

## Ready for the next stage?

Ready for **review, commit and testing on a test host and a real phone**. Not ready to be put in front of the public.

## Something that happened during the work

At 14:18 a dev server was started from your VS Code on the uncommitted code, using your real `backend/data`. It switched
`history.db` to write-ahead logging. The file passes its integrity check and no old run was changed. This work itself wrote
no record there (`evidence/integrity_checks.txt`).
