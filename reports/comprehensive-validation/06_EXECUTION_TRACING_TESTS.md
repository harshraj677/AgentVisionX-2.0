# 06. Execution tracing

Date 2026-12-11. Mocked scenarios: `harness/test_audit_orchestration.py` (TRC), `test_audit_features.py` (HIS). Real socket:
`harness/live_server_tests.py`. Real provider: report 08. Browser: report 03.

## Event lifecycle

| Check | Result | Where |
|---|---|---|
| Sequence numbers contiguous, IDs unique, one terminal event | pass | scripted runs, 8 real runs (47–71 events), load runs |
| Node states move only through allowed transitions | pass | existing `test_executions_unit.py` |
| Run totals equal the sum of per-call records | pass | 8 real runs |
| WebSocket snapshot plus later events equals the server log | pass (14 + 57 = 71) | TRC-01 |
| Every run's stream complete under load (360 runs with history on, 360 without) | pass | `evidence/server_tests.json` |

## Fault injection

| Fault | Result |
|---|---|
| Socket dropped mid-run, events missed, reconnect | new snapshot covers them, rest arrive without a gap; 7 ms on a real socket (25 events missed) |
| Connect after the run ended | final snapshot, then close 1000 |
| Subscriber too slow (queue of 256 fills) | marked as overflowed and closed with 1013, never skipped silently |
| WebSocket unavailable in the browser | polling reaches the final answer (WEB-04) |
| Page reloaded mid-run | run resumes when the conversation is reopened from History (WEB-03) |
| Blocked secret in the query | run fails at the privacy gate; secret absent from snapshot, events, history, usage; no model call |
| Cancel | unfinished work cancelled, no later model call |
| **Server process killed mid-run, restarted** | **run still reads "running"** and its socket sends only heartbeats until marked interrupted after 660 s (F-05). Events after the last save were lost (14 before the kill, 12 after) |

## Persistence, replay, export

- After a restart on the same history file, a finished run's snapshot, events and metrics are identical (HIS-01).
- Replay opens a finished run without creating a new execution (WEB-07).
- The exported JSON equals `GET /api/executions/{id}` (WEB-06).
- History writes were the main performance cost and were fixed (BUG-008, report 13).

## Not tested

Delivery across a real network or through a reverse proxy; several server processes (state is held in one process); history
retention at large volume; the disk filling up during a run.
