/** Pure calculations for the Overview dashboard. Everything is derived from the usage and execution records the
 *  backend returns; the backend has no date filter on its totals, so a chosen range is applied here and the result
 *  says when the records on hand do not cover the whole range. */
import type { AgentUsage, UsageBucket } from '@/types/usage';

import type { ExecutionRow } from './executions';

export type RangeKey = '24h' | '7d' | '30d' | 'all';
export const RANGES: { key: RangeKey; label: string; ms: number | null }[] = [
  { key: '24h', label: 'Last 24 Hours', ms: 86_400_000 },
  { key: '7d', label: 'Last 7 Days', ms: 7 * 86_400_000 },
  { key: '30d', label: 'Last 30 Days', ms: 30 * 86_400_000 },
  { key: 'all', label: 'All Time', ms: null },
];
/** How many recorded executions the backend returns at most; a full page means older ones may be missing. */
export const RECORDED_LIMIT = 100;

const at = (r: ExecutionRow) => Date.parse(r.startedAt);
export const rangeMs = (key: RangeKey) => RANGES.find((r) => r.key === key)!.ms;

export function inRange(rows: ExecutionRow[], key: RangeKey, now: number, previous = false): ExecutionRow[] {
  const ms = rangeMs(key);
  if (ms == null) return previous ? [] : rows;
  const end = previous ? now - ms : now;
  return rows.filter((r) => at(r) > end - ms && at(r) <= end);
}

/** True when the records held cannot be shown to reach back to `since`. */
export function mayBeTruncated(rows: ExecutionRow[], recordedCount: number, since: number): boolean {
  if (recordedCount < RECORDED_LIMIT || !rows.length) return false;
  return Math.min(...rows.map(at)) > since;
}

export interface Change {
  pct: number | null;
}
/** Percentage change against the previous period, or null when there is nothing real to compare with. */
export function change(current: number, previous: number): number | null {
  return previous > 0 ? ((current - previous) / previous) * 100 : null;
}

export function tokensInRange(buckets: UsageBucket[], key: RangeKey, now: number) {
  const ms = rangeMs(key);
  const picked = ms == null ? buckets : buckets.filter((b) => Date.parse(b.start) + 86_400_000 > now - ms);
  const reported = picked.filter((b) => b.total_tokens != null);
  return {
    total: reported.length ? reported.reduce((n, b) => n + (b.total_tokens ?? 0), 0) : null,
    unreportedCalls: picked.reduce((n, b) => n + b.calls_without_usage, 0),
    calls: picked.reduce((n, b) => n + b.model_calls, 0),
    buckets: picked,
  };
}

export interface AgentRow {
  id: string;
  name: string;
  runs: number;
  failed: number | null;
  tokens: number | null;
  tokenCalls: number;
  usesModel: boolean;
  share: number | null;
}

/** All Time uses the backend's per-agent totals. A shorter range can only count the executions each agent took part
 *  in, because the backend does not break tokens or failures down by agent and date. */
export function agentActivity(registry: { id: string; name: string }[], usage: AgentUsage[], rows: ExecutionRow[], key: RangeKey): AgentRow[] {
  const items = registry.map((a) => {
    const u = usage.find((x) => x.agent_id === a.id);
    if (key === 'all') return { id: a.id, name: a.name, runs: u?.runs ?? 0, failed: u?.failed ?? 0, tokens: u?.total_tokens ?? null, tokenCalls: u?.model_calls ?? 0, usesModel: u?.uses_model ?? a.id !== 'search' };
    return { id: a.id, name: a.name, runs: rows.filter((r) => r.agents.includes(a.id)).length, failed: null, tokens: null, tokenCalls: 0, usesModel: u?.uses_model ?? a.id !== 'search' };
  });
  const total = items.reduce((n, i) => n + i.runs, 0);
  return items.map((i) => ({ ...i, share: total ? (i.runs / total) * 100 : null }));
}
