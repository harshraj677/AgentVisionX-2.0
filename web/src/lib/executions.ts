/** Pure combining of execution data. Live traces come from server memory; older rows come from the usage record and
 *  have no query or trace. Nothing is filled in. */
import type { ExecutionStatus } from '@/types/execution';
import type { UsageExecution } from '@/types/usage';

import type { ExecutionSummary } from './api';

export interface ExecutionRow {
  id: string;
  query: string | null;
  workflow: string;
  agents: string[];
  status: ExecutionStatus;
  startedAt: string;
  durationMs: number | null;
  tokens: number | null;
  modelCalls: number | null;
  error: string | null;
  hasTrace: boolean;
}

export function mergeExecutions(live: ExecutionSummary[], recorded: UsageExecution[]): ExecutionRow[] {
  const usage = new Map(recorded.map((r) => [r.execution_id, r]));
  const rows: ExecutionRow[] = live.map((e) => ({
    id: e.execution_id,
    query: e.query,
    workflow: e.workflow,
    agents: e.agents,
    status: e.status,
    startedAt: e.created_at,
    durationMs: e.duration_ms,
    tokens: e.usage?.total_tokens ?? null,
    modelCalls: usage.get(e.execution_id)?.model_calls ?? null,
    error: e.error?.message ?? null,
    hasTrace: true,
  }));
  const seen = new Set(rows.map((r) => r.id));
  for (const r of recorded) {
    if (seen.has(r.execution_id)) continue;
    rows.push({
      id: r.execution_id,
      query: null,
      workflow: r.workflow,
      agents: r.agents,
      status: r.status as ExecutionStatus,
      startedAt: r.started_at,
      durationMs: r.duration_ms,
      tokens: r.total_tokens,
      modelCalls: r.model_calls,
      error: null,
      hasTrace: false,
    });
  }
  return rows.sort((a, b) => Date.parse(b.startedAt) - Date.parse(a.startedAt));
}

export type SortKey = 'startedAt' | 'durationMs' | 'tokens';

export function filterExecutions(rows: ExecutionRow[], status: 'all' | ExecutionStatus, search: string, sort: SortKey, ascending: boolean) {
  const needle = search.trim().toLowerCase();
  const value = (r: ExecutionRow) => (sort === 'startedAt' ? Date.parse(r.startedAt) : r[sort]);
  return rows
    .filter((r) => status === 'all' || r.status === status)
    .filter((r) => !needle || [r.id, r.query, r.workflow, r.error, ...r.agents].some((v) => v?.toLowerCase().includes(needle)))
    .sort((a, b) => {
      const x = value(a);
      const y = value(b);
      if (x == null || y == null) return x == null ? (y == null ? 0 : 1) : -1; // unknown values last, either way
      return ascending ? x - y : y - x;
    });
}

/** Finished runs per local day, oldest first. */
export function outcomesByDay(rows: ExecutionRow[]) {
  const days = new Map<string, { day: string; completed: number; failed: number; cancelled: number }>();
  for (const r of [...rows].reverse()) {
    if (r.status !== 'completed' && r.status !== 'failed' && r.status !== 'cancelled') continue;
    const day = new Date(r.startedAt).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
    const entry = days.get(day) ?? { day, completed: 0, failed: 0, cancelled: 0 };
    entry[r.status] += 1;
    days.set(day, entry);
  }
  return [...days.values()];
}

export function averageDuration(rows: ExecutionRow[]): { ms: number | null; count: number } {
  const known = rows.filter((r) => r.durationMs != null);
  return { ms: known.length ? known.reduce((sum, r) => sum + r.durationMs!, 0) / known.length : null, count: known.length };
}
