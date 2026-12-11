# Performance report

Machine: Windows 11 10.0.26300, Intel Core Ultra 5 125H (18 logical processors), 15.4 GB, one server process, stand-in
model (no network). Old = the code at the start of this cycle; new = now. Same machine and script.

**Timings on this laptop vary several-fold between identical runs, so no speed change is claimed in either direction.**

End-to-end time per run, milliseconds (median; two runs of each where available).

| History on disk | Old | New |
|---|---|---|
| 1 at a time | 68.6; 280.9 | 71.4; 67.3 |
| 5 | 419; 1297 | 446; 376 |
| 10 | 994; 1285 | 940; 745 |
| 20 | 1661; 1348 | 1682; 5464 |

| Model delayed 200 ms | Old | New |
|---|---|---|
| 1 | 1412; 1628 | 1301; 1394 |
| 20 | 2941; 6924 | 14265; 6762 |

| New code, first round | p95 ms | runs per second | memory MB | success |
|---|---|---|---|---|
| history on, 1 | 184 | 11.5 | 220 | 60/60 |
| history on, 20 | 2467 | 10.5 | 299 | 100/100 |
| history off, 20 | 1789 | 15.2 | 295 | 100/100 |

The repeat round had one run of 100 that did not complete (history on, 20 concurrent). Five further rounds of that load
completed 500 of 500 (`load_errors.json`).

Full p95, throughput and memory per case: `evidence/server_tests.txt`, `perf_*.txt`.

## Cost of the new checks

- Name finder on 500,000 characters: at most 0.4 s.
- Instruction detector on 60,000 unpunctuated characters: at most 0.09 s (13 s before it was corrected).

## Recovery

After a forced server stop during a run, the run is closed as failed on restart. A dropped live connection reconnects with
no missing events.

## Not tested

Real providers under load, long soak, many viewers of one run, PostgreSQL under load or with added latency.
