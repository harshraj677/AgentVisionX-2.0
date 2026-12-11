# 13. Performance

Date 2026-12-11. `harness/live_server_tests.py`. Raw: `evidence/server_tests_before_fix.json`, `evidence/server_tests.json`.

## Method

- Windows 11 (10.0.26300), Intel Core Ultra 5 125H (18 logical CPUs), 15.4 GB RAM, Python 3.13.7, SQLite on a local disk.
- A real single-process uvicorn server with the real application; the model, search and embeddings are **stand-ins**.
  Client and server on the same machine over loopback.
- Each run uses all five agents (71 events) and follows the run over a WebSocket until the terminal event.
- 5 warm-up runs, then 60 runs at concurrency 1 and 100 each at 5, 10 and 20.
- These numbers are **application overhead**. A real run is dominated by model time (5–26 s in report 08).
- One measurement session. Other programs were running. Do not compare with figures from another machine.

## End-to-end time per run, ms (median / mean / p95), and runs per second

| Concurrency | History on, before fix | History on, after fix | History off |
|---|---|---|---|
| 1 | 357 / 467 / 1596 · 2.1/s | **71 / 78 / 122 · 11.7/s** | 46 / 52 / 94 · 17.1/s |
| 5 | 1976 / 2348 / 3282 · 2.1/s | **424 / 500 / 962 · 9.3/s** | 236 / 348 / 1124 · 13.5/s |
| 10 | 4801 / 4641 / 5628 · 2.1/s | **888 / 975 / 1474 · 9.8/s** | 439 / 481 / 808 · 19.3/s |
| 20 | 8585 / 8492 / 9839 · 2.2/s | **1738 / 1908 / 3063 · 9.8/s** | 879 / 1183 / 2154 · 15.8/s |

The "history off" column is from the second session. History is on by default.

With a stand-in model that takes 200 ms per call (history on), concurrency 20: before 9501 ms median at 2.1/s, after
2569 ms at 7.7/s.

## Event delivery

| Concurrency | Before fix, median / p95 ms | After fix |
|---|---|---|
| 1 | 87 / 186 | 20 / 40 |
| 5 | 509 / 1757 | 132 / 340 |
| 10 | 1061 / 2769 | 284 / 978 |
| 20 | 2157 / 5294 | 511 / 1347 |

Success was 100% and every run's event stream was complete in every row of both sessions.

## Resources

Server resident memory rose from about 216 MB to about 300 MB across a session. CPU time per level is in the raw files.

## BUG-008: the cause

Every event was its own disk commit, using SQLite's default journal (two disk syncs per commit), on the thread that serves
all requests. Isolated measurement for one 71-event run (`harness/history_write_bench.py`): **300 ms as shipped, 7.5 ms with
write-ahead logging**. The fix enables that for run recording; data you save yourself (prompts, prices, datasets) is still
synced on each write. Trade-off: after a power cut the last few events of a run may be missing. The file cannot be
corrupted by it.

## What remains

- History still costs time under load, and one process serves everything: with a stand-in model, throughput tops out near
  10 runs per second with history on and 15–19 with it off.
- Rate limits and provider health are held in memory, so a second server process would not share them.
- Linux disks usually sync faster than this Windows machine, so the "before" penalty there is likely smaller. Not measured.

## Reconnect and restart

| Test | Result |
|---|---|
| Socket dropped mid-run, 25 events missed, reconnected | new snapshot in 7–8 ms covers them; the rest arrive without a gap |
| Server killed mid-run and restarted | run is still listed, but reads **"running"** and its WebSocket only sends heartbeats. It is shown as interrupted after 660 s (documented limitation, not changed) |

## Not measured

Load against real providers; long-duration (soak) behaviour; many WebSocket viewers of one run; PostgreSQL under load;
mobile client performance.
