"""Durable execution history in its own SQLite file (HISTORY_DB_PATH).

Unlike the usage ledger, this file HOLDS TEXT: the same privacy-checked snapshot and events the API already returns
(the query only after the input privacy gate approved it, replies only after the response scan). Rejected text, search
page content and conversation history are never written. HISTORY_ENABLED=false turns it off.

Every read is filtered by owner. Writing never breaks a request: failures are logged (type only) and swallowed.
Schema changes are additive and tracked with PRAGMA user_version."""
import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from app.core.errors import AppError
from app.schemas.execution import ExecutionError, ExecutionEvent, ExecutionLog, ExecutionSnapshot

logger = logging.getLogger("agentvision.history")

# One entry per schema version; never edit a released entry, append a new one.
MIGRATIONS = [
    """
    CREATE TABLE IF NOT EXISTS runs (
      execution_id TEXT PRIMARY KEY, owner TEXT NOT NULL, workflow TEXT NOT NULL, source TEXT NOT NULL,
      status TEXT NOT NULL, category TEXT, agents TEXT NOT NULL DEFAULT '[]', config TEXT NOT NULL DEFAULT '{}',
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL, snapshot TEXT);
    CREATE INDEX IF NOT EXISTS runs_owner ON runs (owner, created_at);
    CREATE INDEX IF NOT EXISTS runs_owner_workflow ON runs (owner, workflow, created_at);
    CREATE TABLE IF NOT EXISTS events (
      execution_id TEXT NOT NULL, seq INTEGER NOT NULL, event TEXT NOT NULL, PRIMARY KEY (execution_id, seq));
    """,
    # Development mode: which other device started a run (NULL: this computer, or a signed-in user).
    "ALTER TABLE runs ADD COLUMN client TEXT;",
    # Prompt Playground. Saved by explicit user action, so retention does not remove them.
    """
    CREATE TABLE IF NOT EXISTS prompts (
      id TEXT PRIMARY KEY, owner TEXT NOT NULL, client TEXT, name TEXT NOT NULL, created_at TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS prompts_owner ON prompts (owner, created_at);
    CREATE TABLE IF NOT EXISTS prompt_versions (
      id TEXT PRIMARY KEY, prompt_id TEXT NOT NULL, version INTEGER NOT NULL, text TEXT NOT NULL,
      config TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE (prompt_id, version));
    """,
    # Cost settings (entered by the user; the app ships no prices) and evaluations.
    """
    CREATE TABLE IF NOT EXISTS prices (
      id TEXT PRIMARY KEY, owner TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
      input_per_mtok REAL NOT NULL, output_per_mtok REAL NOT NULL, note TEXT NOT NULL, effective_from TEXT NOT NULL,
      created_at TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS prices_owner ON prices (owner, provider, model, effective_from);
    CREATE TABLE IF NOT EXISTS budgets (
      owner TEXT NOT NULL, period TEXT NOT NULL, amount REAL NOT NULL, warn_percent INTEGER NOT NULL,
      updated_at TEXT NOT NULL, PRIMARY KEY (owner, period));
    CREATE TABLE IF NOT EXISTS datasets (
      id TEXT PRIMARY KEY, owner TEXT NOT NULL, client TEXT, name TEXT NOT NULL, cases TEXT NOT NULL,
      created_at TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS datasets_owner ON datasets (owner, created_at);
    CREATE TABLE IF NOT EXISTS eval_runs (
      id TEXT PRIMARY KEY, dataset_id TEXT NOT NULL, owner TEXT NOT NULL, client TEXT, label TEXT NOT NULL,
      status TEXT NOT NULL, model_assisted INTEGER NOT NULL, config TEXT NOT NULL, total INTEGER NOT NULL,
      created_at TEXT NOT NULL, completed_at TEXT);
    CREATE INDEX IF NOT EXISTS eval_runs_owner ON eval_runs (owner, dataset_id, created_at);
    CREATE TABLE IF NOT EXISTS eval_results (
      run_id TEXT NOT NULL, position INTEGER NOT NULL, execution_id TEXT, result TEXT NOT NULL,
      PRIMARY KEY (run_id, position));
    """,
]

# `client` limits a development-mode caller on another device to their own runs; NULL (None) means no limit.
_VISIBLE = "(? IS NULL OR {0}client = ?)"

# A run still "running" in the file, absent from memory and silent this long, was cut off by a server stop. The longest
# configurable execution timeout is 600 s.
STALE_AFTER = timedelta(seconds=660)
_LOG_EVENTS = ("node.log", "agent.log")


def _interrupted() -> ExecutionError:
    return ExecutionError(code="server_interrupted", status_code=503,
                          message="The server stopped before this execution finished.")


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class HistoryStore:
    def __init__(self, path: str, retention_days: int = 90, enabled: bool = True,
                 now=lambda: datetime.now(timezone.utc)) -> None:
        self._path, self.retention_days, self.enabled, self._now = path, retention_days, enabled, now
        self._db: sqlite3.Connection | None = None
        self._lock = threading.RLock()

    def _connect(self) -> sqlite3.Connection:
        """Lazy, so importing the app creates no file."""
        if self._db is None:
            if self._path != ":memory:":
                Path(self._path).parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self._path, check_same_thread=False, timeout=2)
            version = db.execute("PRAGMA user_version").fetchone()[0]
            for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
                db.executescript(f"BEGIN;{script};PRAGMA user_version={number};COMMIT;")
            db.row_factory = sqlite3.Row
            if self._path != ":memory:":
                # A run records every event as it happens, on the event loop. With the default journal each of those
                # commits waits for the disk twice. WAL with NORMAL survives a process crash; a power cut can drop the
                # last few events, never corrupt the file. Data the user saves is still synced (see `transaction`).
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("PRAGMA synchronous=NORMAL")
            self._db = db
        return self._db

    @property
    def available(self) -> bool:
        if not self.enabled:
            return False
        try:
            with self._lock:
                self._connect()
            return True
        except (OSError, sqlite3.Error) as exc:
            logger.warning("history database unavailable: %s", type(exc).__name__)
            return False

    def _write(self, *statements: tuple[str, tuple]) -> None:
        if not self.enabled:
            return
        try:
            with self._lock:
                db = self._connect()
                with db:
                    for sql, args in statements:
                        db.execute(sql, args)
        except (OSError, sqlite3.Error) as exc:
            logger.warning("history not recorded: %s", type(exc).__name__)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """For data the user asked to save: unlike run recording, a failure is reported, not swallowed."""
        if not self.enabled:
            raise AppError(503, "history_disabled", "This needs server history, which is switched off (HISTORY_ENABLED).")
        try:
            with self._lock:
                db = self._connect()
                outer = not db.in_transaction
                if outer:
                    db.execute("PRAGMA synchronous=FULL")
                try:
                    with db:
                        yield db
                finally:
                    if outer and self._path != ":memory:":
                        db.execute("PRAGMA synchronous=NORMAL")
        except (OSError, sqlite3.Error) as exc:
            logger.warning("history operation failed: %s", type(exc).__name__)
            raise AppError(503, "history_unavailable", "The server could not read or save this right now.") from None

    def runs_where(self, condition: str, args: tuple, limit: int) -> list[tuple[ExecutionSnapshot, dict[str, Any]]]:
        """Newest first: (snapshot, {source, config, created_at}). `condition` is code-written SQL, never user text."""
        rows = self._read(f"SELECT * FROM runs WHERE snapshot IS NOT NULL AND {condition} "
                          "ORDER BY created_at DESC, rowid DESC LIMIT ?", (*args, limit))
        return [(self._snapshot(r), {"source": r["source"], "config": json.loads(r["config"]),
                                     "created_at": r["created_at"]}) for r in rows]

    def _read(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        if not self.enabled:
            return []
        try:
            with self._lock:
                return self._connect().execute(sql, args).fetchall()
        except (OSError, sqlite3.Error) as exc:
            logger.warning("history not readable: %s", type(exc).__name__)
            return []

    # ---- writing ------------------------------------------------------------------------------------------------

    def start(self, execution_id: str, owner: str | None, workflow: str, source: str, config: dict[str, Any],
              client: str | None = None) -> None:
        now = _iso(self._now())
        self._prune()
        self._write(("INSERT OR IGNORE INTO runs (execution_id, owner, workflow, source, status, config, created_at, "
                     "updated_at, client) VALUES (?,?,?,?,?,?,?,?,?)",
                     (execution_id, owner or "", workflow, source, "running", json.dumps(config), now, now, client)))

    def record(self, event: ExecutionEvent, snapshot) -> None:
        """Stores one event. The snapshot is refreshed on every state change (`snapshot` is called only then)."""
        if not self.enabled:
            return
        # REPLACE: if a run was closed as interrupted while another process was still working on it, its own events win.
        statements = [("INSERT OR REPLACE INTO events VALUES (?,?,?)",
                       (event.execution_id, event.seq, event.model_dump_json()))]
        now = _iso(self._now())
        if event.event_type not in _LOG_EVENTS:
            state = snapshot()
            orchestration = state.orchestration or {}
            statements.append((
                "UPDATE runs SET status=?, category=?, agents=?, snapshot=?, updated_at=? WHERE execution_id=?",
                (state.status, (orchestration.get("routing") or {}).get("task_category"),
                 json.dumps(orchestration.get("selected_agents") or []), state.model_dump_json(), now,
                 event.execution_id)))
        self._write(*statements)

    def recover_interrupted(self) -> int:
        """Closes runs a stopped server left unfinished: running steps fail, waiting steps are skipped, and a final
        event is recorded. Called at startup, when nothing in this process can be running yet. One server process per
        history file is assumed (as deployed). Returns the number of runs closed."""
        from app.executions.trace import ExecutionRecorder  # imported here: executions imports this module

        closed = 0
        for row in self._read("SELECT * FROM runs WHERE status IN ('pending','running')"):
            try:
                if not row["snapshot"]:  # stopped before anything was recorded: nothing to show
                    self._write(("UPDATE runs SET status='failed' WHERE execution_id=?", (row["execution_id"],)))
                    continue
                state = ExecutionSnapshot.model_validate_json(row["snapshot"])
                # Log lines are saved without refreshing the snapshot, so catch it up before adding anything.
                for r in self._read("SELECT event FROM events WHERE execution_id=? AND seq>? ORDER BY seq",
                                    (state.execution_id, state.last_seq)):
                    event = ExecutionEvent.model_validate_json(r["event"])
                    state.last_seq = event.seq
                    if event.event_type in _LOG_EVENTS:
                        state.logs.append(ExecutionLog.model_validate(event.data["log"]))
                recorder = ExecutionRecorder.resume(state, lambda e: self.record(e, recorder.snapshot))
                recorder.fail(_interrupted())
                closed += 1
            except Exception as exc:  # one unreadable record must not stop the server from starting
                logger.warning("history run not recovered: %s", type(exc).__name__)
        return closed

    def _prune(self) -> None:
        """Retention: runs older than HISTORY_RETENTION_DAYS are removed (0 keeps everything)."""
        if self.retention_days <= 0:
            return
        cutoff = _iso(self._now() - timedelta(days=self.retention_days))
        self._write(
            ("DELETE FROM events WHERE execution_id IN (SELECT execution_id FROM runs WHERE created_at < ?)", (cutoff,)),
            ("DELETE FROM runs WHERE created_at < ?", (cutoff,)))

    # ---- reading ------------------------------------------------------------------------------------------------

    def _snapshot(self, row: sqlite3.Row) -> ExecutionSnapshot | None:
        if not row["snapshot"]:
            return None
        state = ExecutionSnapshot.model_validate_json(row["snapshot"])
        if state.status in ("pending", "running") and row["updated_at"] < _iso(self._now() - STALE_AFTER):
            # Shown as interrupted; the stored record is left exactly as it was written.
            state.status, state.current_node_id = "failed", None
            state.error = _interrupted()
            for node in state.nodes:
                if node.status in ("running", "queued", "pending"):
                    node.status = "cancelled" if node.status == "running" else "skipped"
        return state

    def get(self, execution_id: str, owner: str | None, client: str | None = None) -> ExecutionSnapshot | None:
        rows = self._read(f"SELECT * FROM runs WHERE execution_id=? AND owner=? AND {_VISIBLE.format('')}",
                          (execution_id, owner or "", client, client))
        return self._snapshot(rows[0]) if rows else None

    def events(self, execution_id: str, owner: str | None, after: int = 0,
               client: str | None = None) -> list[ExecutionEvent]:
        rows = self._read(
            "SELECT e.event FROM events e JOIN runs r ON r.execution_id = e.execution_id "
            f"WHERE e.execution_id=? AND r.owner=? AND e.seq>? AND {_VISIBLE.format('r.')} ORDER BY e.seq",
            (execution_id, owner or "", after, client, client))
        return [ExecutionEvent.model_validate_json(r["event"]) for r in rows]

    def details(self, execution_id: str, owner: str | None) -> dict[str, Any] | None:
        rows = self._read("SELECT source, config FROM runs WHERE execution_id=? AND owner=?", (execution_id, owner or ""))
        return {"source": rows[0]["source"], "config": json.loads(rows[0]["config"])} if rows else None

    def list(self, owner: str | None, *, limit: int = 100, offset: int = 0, workflow: str | None = None,
             status: str | None = None, since: str | None = None, until: str | None = None,
             client: str | None = None) -> tuple[list[tuple[ExecutionSnapshot, str]], int]:
        """Newest first, as (snapshot, source), with the total number of matching runs."""
        where, args = ["owner=?", "snapshot IS NOT NULL"], [owner or ""]
        for clause, value in (("workflow=?", workflow), ("status=?", status), ("created_at>=?", since),
                              ("created_at<?", until)):
            if value:
                where.append(clause)
                args.append(value)
        if client is not None:
            where.append("client=?")
            args.append(client)
        condition = " AND ".join(where)
        total = self._read(f"SELECT COUNT(*) AS n FROM runs WHERE {condition}", tuple(args))
        rows = self._read(f"SELECT * FROM runs WHERE {condition} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
                          (*args, limit, offset))
        return [(self._snapshot(r), r["source"]) for r in rows], total[0]["n"] if total else 0

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None
