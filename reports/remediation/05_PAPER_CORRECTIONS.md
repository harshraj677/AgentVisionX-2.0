# Paper corrections (the six from audit report 16, updated)

The paper's source was not edited. The paper's experiments ran on a 2-core Linux VM; everything measured here ran on a
Windows 11 laptop, so laptop timings are a cross-check, not replacements.

## Figures checked against output files

| Claim | Paper | Laptop, audit session | Laptop, this session |
|---|---|---|---|
| E2 median overhead, C1 to C5 | 9.9 to 24.7 ms | 13.1 to 25.9 ms | 38.9 to 89.3 ms |
| E1 agent phase, C5 to C6 | 731 to 536 ms | 764 to 564 ms | 808 to 604 ms |
| E1 "within 3% of summed agent time" | C1 to C5 | not rechecked here | not met: C5 is 7% above, C1 10% |
| E3 median delivery delay | 3.9 to 4.6 ms | 6.6 to 7.9 ms | 11.6 to 13.8 ms (p95 up to 26.5; paper says at most 7.3) |
| E3 contiguous and replayable | 60 of 60 | 60 of 60 | 60 of 60 |
| E4 table, 459 completed runs | | identical | identical |
| E5 (15/22 revisions, 6/8 rejected, 40/40) | | identical | identical |
| E6 (20 of 20, two router calls) | | identical | identical |
| Privacy corpus 160/47/8/161, 95.2%, 77.3%, 0.853 | | identical | identical |
| Events per run 47 or 71 | | same | same |

The counts and outcomes reproduce. The timings depend heavily on the machine and even the session.

## 1. Overhead (abstract, VI-D, conclusion)

Say where and how it was measured. For VI-D, add: "These figures were measured on the test VM with run history held in
memory; absolute times vary considerably with the machine." In the abstract and conclusion write "tens of milliseconds
per run with in-memory history". Do not quote the audit's "71 ms against 46 ms": later runs of the same single-client load
test on the same laptop gave 222 to 230 ms with history on disk and 130 to 183 ms without. For E1, keep "within 3%" only
as a statement about the VM.

## 2. Tests (VI-B)

Replace the paragraph with: "The backend suite collected 1,793 tests. 1,757 passed in the default run; the 36 skipped
there need a PostgreSQL+pgvector database (32) or real provider keys (4), and all of them passed in separate runs that
supplied these. The web (103) and mobile (101) suites passed (11 Dec. 2026, Windows 11, Python 3.13.7). An OCR time-out
test that had failed earlier exposed a limit that could be overrun; it has been fixed." Section VI-A names Python 3.13.18
and Linux for the experiments, so keep the two environments distinct.

## 3. Model access (IV)

Replace "falls back only on transient errors (timeouts, rate limits, overload)" with "falls back on timeouts, rate limits,
overload, provider errors (including connection and server errors) and unknown-model errors". Replace "never to a pricier
model unless the operator allows it" with "without an administrator's provider priority list, never to a pricier model by
default; with such a list, in its order regardless of price". Add: "Authentication, unknown-model and quota failures
remove a model immediately."

## 4. Privacy (abstract, IV-A, VI-H)

Add to VI-H: "On a second set of 66 texts written during a later audit, precision and recall were both 80.6% (29 true
positives, 7 false negatives, 7 false positives, 23 true negatives); technology names were read as person names. After
adding an allowlist of technical names, precision on the same set was 96.7% with recall unchanged; because the set had
been seen, this second figure is not an independent result." Add to IV-A that person findings on listed technology names
are suppressed. Note for the authors: that set was written by the AI assistant that did the audit, not by an outside
party, so do not call it third-party.

## 5. Page text (V-D)

Replace "is excluded from everything serialised to clients" with "is excluded from what is sent to clients except a
snippet of at most 300 characters per source".

## 6. Not evaluated (VI-J)

Remove routing accuracy, real-provider latency and tokens, OCR, document answering, concurrent load and socket delivery
from the list only if the results are reported with their limits:

- Routing: 27 of 30 queries (90%) with both scored flags right, one annotator, research flag not scored.
- Real executions: 8 completed in the audit, 5.5 to 26.3 s, Gemini 2.5 Flash only; two other runs did not complete.
- OCR, documents, load: small made-up inputs, a stand-in model for load, loopback network only.

Otherwise keep the sentence and write "in the experiments reported here".

## Other statements affected by this cycle

- Persistence: a run cut off by a crash is now closed as failed at the next start (one server process assumed). The
  audit's "reads running for 660 s" caveat no longer applies.
- A budget with any unpriced call now reads "unknown".
