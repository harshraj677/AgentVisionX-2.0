"""Usage ledger in a local SQLite file (its own file: the documents database is not touched).

One row per real provider call, one per execution, one per agent pass. No query, reply or source text is stored.
Token columns are NULL when the provider reported nothing: SUM() skips NULLs, so a total is the sum of REPORTED
calls only and `calls_without_usage` says how many are missing. Nothing is ever estimated here.

Recording never breaks a request: failures are logged and swallowed."""
import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.schemas.chat import Usage
from app.usage.context import usage_agent, usage_scope

logger = logging.getLogger("agentvision.usage")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
  id INTEGER PRIMARY KEY, owner TEXT NOT NULL, execution_id TEXT, conversation_id TEXT, workflow TEXT NOT NULL,
  agent TEXT, provider TEXT NOT NULL, model TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER,
  total_tokens INTEGER, outcome TEXT NOT NULL, ts TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS calls_owner ON calls (owner, ts);
CREATE INDEX IF NOT EXISTS calls_execution ON calls (owner, execution_id);
CREATE TABLE IF NOT EXISTS executions (
  execution_id TEXT PRIMARY KEY, owner TEXT NOT NULL, conversation_id TEXT, workflow TEXT NOT NULL,
  status TEXT NOT NULL, category TEXT, agents TEXT NOT NULL DEFAULT '[]', duration_ms REAL, ts TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS executions_owner ON executions (owner, ts);
CREATE TABLE IF NOT EXISTS agent_runs (
  execution_id TEXT NOT NULL, node_id TEXT NOT NULL, owner TEXT NOT NULL, agent TEXT NOT NULL, status TEXT NOT NULL,
  duration_ms REAL, attempts INTEGER NOT NULL, ts TEXT NOT NULL, PRIMARY KEY (execution_id, node_id));
"""

_ADDED_COLUMNS = (("latency_ms", "INTEGER"), ("task", "TEXT"), ("retry", "INTEGER"), ("fallback_reason", "TEXT"))

_TOKENS = ("SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens, SUM(total_tokens) AS total_tokens, "
           "COUNT(*) AS model_calls, COALESCE(SUM(total_tokens IS NULL), 0) AS calls_without_usage")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class UsageStore:
    def __init__(self, path: str) -> None:
        self._path = path
        self._db: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self.persistence = "memory" if path == ":memory:" else "sqlite"

    def _connect(self) -> sqlite3.Connection:
        """Lazy, so importing the app creates no file. Falls back to memory if the file cannot be written."""
        if self._db is None:
            try:
                if self._path != ":memory:":
                    Path(self._path).parent.mkdir(parents=True, exist_ok=True)
                db = sqlite3.connect(self._path, check_same_thread=False, timeout=2)
                db.executescript(_SCHEMA)
            except (OSError, sqlite3.Error) as exc:
                logger.warning("usage database unavailable (%s); keeping usage in memory only", type(exc).__name__)
                self.persistence = "memory"
                db = sqlite3.connect(":memory:", check_same_thread=False)
                db.executescript(_SCHEMA)
            have = {r[1] for r in db.execute("PRAGMA table_info(calls)").fetchall()}
            for column, kind in _ADDED_COLUMNS:  # files written by an earlier version gain the new columns
                if column not in have:
                    db.execute(f"ALTER TABLE calls ADD COLUMN {column} {kind}")
            db.commit()
            db.row_factory = sqlite3.Row
            self._db = db
        return self._db

    def _write(self, sql: str, rows: list[tuple]) -> None:
        try:
            with self._lock:
                db = self._connect()
                with db:
                    db.executemany(sql, rows)
        except sqlite3.Error as exc:
            logger.warning("usage not recorded: %s", type(exc).__name__)

    def _read(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._connect().execute(sql, args).fetchall()]

    # ---- recording ------------------------------------------------------------------------------------------

    def record_call(self, provider: str, model: str, usage: Usage | None, outcome: str, *, latency_ms: int | None = None,
                    task: str | None = None, retry: int = 0, fallback_reason: str | None = None) -> None:
        scope = usage_scope.get()
        if scope is None:
            return
        u = usage if usage is not None and usage.source == "provider" else Usage()
        self._write("INSERT INTO calls (owner, execution_id, conversation_id, workflow, agent, provider, model, "
                    "input_tokens, output_tokens, total_tokens, outcome, ts, latency_ms, task, retry, fallback_reason) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(scope.owner, scope.execution_id, scope.conversation_id, scope.workflow, usage_agent.get(),
                      provider, model, u.input_tokens, u.output_tokens, u.total_tokens, outcome, _now(),
                      latency_ms, task, retry, fallback_reason)])

    def start_execution(self, execution_id: str, owner: str, workflow: str, conversation_id: str | None) -> None:
        self._write("INSERT OR IGNORE INTO executions (execution_id, owner, conversation_id, workflow, status, ts) "
                    "VALUES (?,?,?,?,?,?)", [(execution_id, owner, conversation_id, workflow, "running", _now())])

    def finish_execution(self, owner: str, snapshot) -> None:
        orchestration = snapshot.orchestration or {}
        self._write("UPDATE executions SET status=?, category=?, agents=?, duration_ms=? WHERE execution_id=? AND owner=?",
                    [(snapshot.status, (orchestration.get("routing") or {}).get("task_category"),
                      json.dumps(orchestration.get("selected_agents") or []), snapshot.duration_ms,
                      snapshot.execution_id, owner)])
        ran = [n for n in snapshot.nodes if n.agent_id and n.started_at]  # skipped or never-started passes did not run
        self._write("INSERT OR REPLACE INTO agent_runs VALUES (?,?,?,?,?,?,?,?)",
                    [(snapshot.execution_id, n.id, owner, n.agent_id, n.status, n.duration_ms, n.attempts, _now())
                     for n in ran])

    # ---- reading: every query is filtered by owner -------------------------------------------------------------

    def totals(self, owner: str, conversation_id: str | None = None) -> dict[str, Any]:
        where, args = "owner=?", [owner]
        if conversation_id:
            where, args = where + " AND conversation_id=?", [*args, conversation_id]
        return self._read(f"SELECT {_TOKENS} FROM calls WHERE {where}", tuple(args))[0]

    def execution_counts(self, owner: str) -> dict[str, int]:
        rows = self._read("SELECT status, COUNT(*) AS n FROM executions WHERE owner=? GROUP BY status", (owner,))
        by = {r["status"]: r["n"] for r in rows}
        return {"total": sum(by.values()), **{s: by.get(s, 0) for s in ("completed", "failed", "cancelled")}}

    def rate_limit_errors(self, owner: str) -> int:
        return self._read("SELECT COUNT(*) AS n FROM calls WHERE owner=? AND outcome='rate_limited'", (owner,))[0]["n"]

    def tracking_since(self, owner: str) -> str | None:
        return self._read("SELECT MIN(ts) AS ts FROM (SELECT ts FROM calls WHERE owner=? UNION ALL "
                          "SELECT ts FROM executions WHERE owner=?)", (owner, owner))[0]["ts"]

    def calls(self, owner: str) -> list[dict[str, Any]]:
        """Every recorded provider call, for cost estimates."""
        return self._read("SELECT ts, execution_id, workflow, agent, provider, model, input_tokens, output_tokens, "
                          "total_tokens FROM calls WHERE owner=?", (owner,))

    def execution_calls(self, owner: str, execution_id: str) -> list[dict[str, Any]] | None:
        """The provider calls of one execution, in order. None when this owner has no such execution."""
        if not self._read("SELECT 1 FROM executions WHERE owner=? AND execution_id=?", (owner, execution_id)):
            return None
        return self._read("SELECT ts, agent, provider, model, input_tokens, output_tokens, total_tokens, outcome, "
                          "latency_ms, retry, fallback_reason FROM calls WHERE owner=? AND execution_id=? ORDER BY id",
                          (owner, execution_id))

    def provider_stats(self, owner: str) -> dict[str, dict[str, Any]]:
        """Per provider: requests, failures, latency of successful calls, reported tokens, backups used and last errors."""
        out: dict[str, dict[str, Any]] = {}
        for row in self._read(
            f"SELECT provider, {_TOKENS}, SUM(outcome != 'success') AS failures, "
            "AVG(CASE WHEN outcome='success' THEN latency_ms END) AS average_latency_ms, "
            "MAX(CASE WHEN outcome='success' THEN ts END) AS last_success_at, "
            "SUM(fallback_reason IS NOT NULL) AS backup_calls FROM calls WHERE owner=? GROUP BY provider", (owner,)):
            out[row.pop("provider")] = {**row, "recent_errors": [], "recent_fallbacks": []}
        for provider, entry in out.items():
            entry["recent_errors"] = self._read(
                "SELECT ts, model, outcome AS code FROM calls WHERE owner=? AND provider=? AND outcome != 'success' "
                "ORDER BY id DESC LIMIT 5", (owner, provider))
            entry["recent_fallbacks"] = self._read(
                "SELECT ts, model, agent, fallback_reason AS reason FROM calls WHERE owner=? AND provider=? "
                "AND fallback_reason IS NOT NULL ORDER BY id DESC LIMIT 5", (owner, provider))
        return out

    def by_model(self, owner: str) -> list[dict[str, Any]]:
        return self._read(f"SELECT provider, model, {_TOKENS} FROM calls WHERE owner=? GROUP BY provider, model "
                          "ORDER BY model_calls DESC", (owner,))

    def by_agent(self, owner: str) -> dict[str, dict[str, Any]]:
        """Token figures per agent label, merged with how its passes went."""
        out: dict[str, dict[str, Any]] = {}
        for row in self._read(f"SELECT agent, {_TOKENS} FROM calls WHERE owner=? AND agent IS NOT NULL GROUP BY agent",
                              (owner,)):
            out.setdefault(row.pop("agent"), {}).update(row)
        for row in self._read(
            "SELECT agent, COUNT(*) AS runs, SUM(status='completed') AS succeeded, SUM(status='failed') AS failed, "
            "SUM(status='cancelled') AS cancelled, AVG(duration_ms) AS average_duration_ms FROM agent_runs "
            "WHERE owner=? GROUP BY agent", (owner,)):
            out.setdefault(row.pop("agent"), {}).update(row)
        return out

    def history(self, owner: str, bucket: str, tz_offset_minutes: int, limit: int) -> list[dict[str, Any]]:
        """Newest `limit` days, weeks (Monday start) or months that have activity, oldest first, in local time."""
        shift = timedelta(minutes=tz_offset_minutes)

        def start_of(ts: str) -> str:
            day = (datetime.fromisoformat(ts) + shift).date()
            if bucket == "week":
                day -= timedelta(days=day.weekday())
            elif bucket == "month":
                day = day.replace(day=1)
            return day.isoformat()

        buckets: dict[str, dict[str, Any]] = {}

        def at(ts: str) -> dict[str, Any]:
            key = start_of(ts)
            return buckets.setdefault(key, {
                "start": key, "input_tokens": None, "output_tokens": None, "total_tokens": None, "model_calls": 0,
                "calls_without_usage": 0, "executions": 0, "by_agent": {}})

        for r in self._read("SELECT ts, agent, workflow, input_tokens, output_tokens, total_tokens FROM calls WHERE owner=?",
                            (owner,)):
            b = at(r["ts"])
            b["model_calls"] += 1
            b["calls_without_usage"] += r["total_tokens"] is None
            for key in ("input_tokens", "output_tokens", "total_tokens"):
                if r[key] is not None:
                    b[key] = (b[key] or 0) + r[key]
            if r["total_tokens"] is not None:
                label = r["agent"] or r["workflow"]
                b["by_agent"][label] = b["by_agent"].get(label, 0) + r["total_tokens"]
        for r in self._read("SELECT ts FROM executions WHERE owner=?", (owner,)):
            at(r["ts"])["executions"] += 1
        return [buckets[k] for k in sorted(buckets)[-limit:]]

    def executions(self, owner: str, limit: int, offset: int, conversation_id: str | None = None) -> list[dict[str, Any]]:
        where, args = "owner=?", [owner]
        if conversation_id:
            where, args = where + " AND conversation_id=?", [*args, conversation_id]
        rows = self._read(f"SELECT * FROM executions WHERE {where} ORDER BY ts DESC, rowid DESC LIMIT ? OFFSET ?",
                          (*args, limit, offset))
        for row in rows:
            row.pop("owner")
            row["agents"] = json.loads(row["agents"])
            row.update(self._read(f"SELECT {_TOKENS} FROM calls WHERE owner=? AND execution_id=?",
                                  (owner, row["execution_id"]))[0])
            row["started_at"] = row.pop("ts")
        return rows
