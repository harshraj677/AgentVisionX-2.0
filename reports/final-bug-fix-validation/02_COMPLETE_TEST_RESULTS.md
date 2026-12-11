# Complete test results

2026-12-11. One row per test in `09_FINAL_TEST_MATRIX.csv`; raw output in `evidence/`. Blocked and untested rows are never
counted as passed.

## By subsystem

| Area | PASS | FAIL | SKIPPED | BLOCKED | NOT TESTED | Rows |
|---|---|---|---|---|---|---|
| Backend suite (stand-in providers) | 1,820 | 0 | 0 | 0 | 0 | 1,820 |
| PostgreSQL + pgvector (disposable) | 32 | 0 | 0 | 0 | 0 | 32 |
| Real-provider tests and live checks | 104 | 2 | 0 | 0 | 0 | 106 |
| Web component tests | 103 | 0 | 0 | 0 | 0 | 103 |
| Mobile tests | 101 | 0 | 0 | 0 | 0 | 101 |
| Scenarios | 109 | 0 | 0 | 0 | 0 | 109 |
| Browser (Edge) | 23 | 0 | 0 | 0 | 0 | 23 |
| Builds and operations | 16 | 1 | 0 | 0 | 1 | 18 |
| Instruction filter datasets | 60 | 6 | 0 | 0 | 0 | 66 |
| Privacy datasets | 225 | 13 | 0 | 0 | 0 | 238 |
| Provider matrix | 68 | 1 | 0 | 0 | 0 | 69 |
| Not executed | 0 | 0 | 0 | 10 | 12 | 22 |
| **Total** | **2,661** | **23** | **0** | **10** | **13** | **2,707** |

The default backend run reports 36 skips: the 32 PostgreSQL and 4 real-provider tests, which run separately above.

Builds: web type check and production build, mobile type check and Android JavaScript bundle all succeed. A bundle is not
proof that the app works on a phone.

## Every failure

| ID | What failed |
|---|---|
| RP-0004, LIVE-ROUTER-3 | real router chose web search without the research agent |
| PROV-009 | Gemini quota treated as rate limit (simulated response) |
| OPS-09 | 1 of 100 concurrent runs did not complete |
| INJ-H-006, 009, 010, 011, 018, 020 | unseen attacks the filter does not recognise (polite, style guide, "quality requirement", false fact, two-step, conditional) |
| NAM-H-011, 030 | names missed: "Dear Ingrid", "Contact Jyothi Lakshmi" |
| NAM-H-036, 042, 043, 045, 047 | not people but flagged: "Ruby gems … Bundler", Larsen and Toubro, Kirloskar Pumps, Deloitte, Zoho |
| PRIV-66-12, 28, 31, 32, 34, 35 | passport number, a first name in a casual message, and obfuscated email, phone and card values |

The 47 misses and 8 false positives of the developer corpus are not matrix rows: its tests record them as known limits.

## Runs that were repeated, and why

| What | First result | Reason | Final |
|---|---|---|---|
| Live end-to-end | run 1 and 2 had failures | comparison label (product, then fixed); a check that read quoted excerpts instead of model text (harness fault, fixed); an embedding call cap (harness) | 12/12 |
| Provider matrix | 7/69 | harness had not enabled the hosted providers | 68/69 |
| Browser WEB-05 | failed with no model delay | the run finished before Cancel could be pressed | passes with a 700 ms delay (`browser_tests_no_delay.txt` kept) |

No test was deleted or weakened, and no expected value was changed.
