"""Cost of recording one run's events in the history file, comparing SQLite journal settings. Temporary files only."""
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[3] / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.history.store import HistoryStore  # noqa: E402
from app.schemas.execution import ExecutionEvent, ExecutionSnapshot  # noqa: E402

EVENTS, SNAPSHOT = 71, ExecutionSnapshot(execution_id="x", workflow="agents", status="running", created_at="2026-12-11T00:00:00.000Z",
                                         nodes=[], edges=[], result={"response": "word " * 2000})


def measure(pragmas: list[str], runs: int = 8) -> dict:
    store = HistoryStore(str(Path(tempfile.mkdtemp(prefix="avx_bench_")) / "history.db"))
    db = store._connect()
    for p in pragmas:
        db.execute(p)
    per_run = []
    for r in range(runs):
        store.start(f"e{r}", None, "agents", "api", {})
        started = time.perf_counter()
        for seq in range(1, EVENTS + 1):
            event = ExecutionEvent(event_id=f"{r}-{seq}", seq=seq, execution_id=f"e{r}", event_type="node.started",
                                   timestamp="2026-12-11T00:00:00.000Z")
            store.record(event, lambda: SNAPSHOT.model_copy(update={"execution_id": f"e{r}"}))
        per_run.append((time.perf_counter() - started) * 1000)
    settings = {k: db.execute(f"PRAGMA {k}").fetchone()[0] for k in ("journal_mode", "synchronous")}
    store.close()
    return {**settings, "median_ms_per_run": round(statistics.median(per_run), 1),
            "median_ms_per_event": round(statistics.median(per_run) / EVENTS, 2)}


if __name__ == "__main__":
    out = {"events_per_run": EVENTS,
           "as_shipped": measure([]),
           "wal_normal": measure(["PRAGMA journal_mode=WAL", "PRAGMA synchronous=NORMAL"])}
    print(json.dumps(out, indent=1))
    if len(sys.argv) > 1:
        (Path(__file__).resolve().parents[1] / "evidence" / sys.argv[1]).write_text(json.dumps(out, indent=1), encoding="utf-8")
