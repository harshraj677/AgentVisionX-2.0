/** Data behind the Chat execution intelligence panel: the live execution snapshot (WebSocket) plus the server's
 *  per-execution metrics (backend/app/schemas/cost.py). Everything here is derived from those two; nothing is made up. */
import { useQuery } from '@tanstack/react-query';

import type { AgentRunResult } from '@/types/agents';
import type { ExecutionLog, ExecutionSnapshot } from '@/types/execution';

import { request } from './api';
import { formatTime } from './format';
import type { BudgetStatus, CostFigures, CostGroup } from './lab';

export interface CallMetric {
  ts: string;
  agent: string | null;
  provider: string;
  model: string;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  outcome: string;
  latency_ms: number | null;
  retry: number | null;
  fallback_reason: string | null;
  cost: number | null;
}

export interface ModelMetric {
  provider: string;
  model: string;
  input_per_mtok: number | null;
  output_per_mtok: number | null;
  price_note: string | null;
  context_window: number | null;
  largest_input_tokens: number | null;
}

export interface Alternative {
  agent: string;
  from_model: string;
  to_model: string;
  current_cost: number;
  alternative_cost: number;
  saving: number;
}

export interface Metrics {
  execution_id: string;
  currency: string;
  totals: CostFigures;
  actual_cost: number | null;
  by_agent: CostGroup[];
  by_model: CostGroup[];
  calls: CallMetric[];
  models: ModelMetric[];
  alternatives: Alternative[];
  budgets: BudgetStatus[];
}

export const finished = (s: ExecutionSnapshot) => s.status === 'completed' || s.status === 'failed' || s.status === 'cancelled';

/** Asked again whenever a step ends, so figures follow a running execution without polling. */
export function useMetrics(snapshot: ExecutionSnapshot | null) {
  const id = snapshot?.execution_id;
  const ended = snapshot?.nodes.filter((n) => n.completed_at).length ?? 0;
  return useQuery({
    queryKey: ['metrics', id, snapshot?.status, ended],
    queryFn: async () => {
      const body = await request<Metrics>(`/api/executions/${encodeURIComponent(id!)}/metrics`);
      if (!body.totals || !Array.isArray(body.calls)) throw new Error('The server sent an unexpected reply.');
      return body;
    },
    enabled: !!id,
    retry: false,
    placeholderData: (previous) => (previous?.execution_id === id ? previous : undefined),
  });
}

const AGENT_LABELS: Record<string, string> = { router: 'Query Routing', workflow: 'Other' };
/** The step name the server gave an agent label, so no agent names are kept here. */
export function agentLabel(snapshot: ExecutionSnapshot, key: string): string {
  return snapshot.nodes.find((n) => n.agent_id === key)?.name ?? AGENT_LABELS[key] ?? key;
}

export type Severity = 'INFO' | 'STEP' | 'MODEL' | 'SUCCESS' | 'WARNING' | 'ERROR';

export function severity(log: ExecutionLog): Severity {
  if (log.level !== 'INFO') return log.level;
  if (log.kind === 'step' || log.kind === 'tool') return 'STEP';
  if (log.kind === 'model') return 'MODEL';
  return log.kind === 'success' ? 'SUCCESS' : 'INFO';
}

export type LogFilter = 'all' | 'info' | 'process' | 'model' | 'success' | 'error';
export const LOG_FILTERS: { key: LogFilter; label: string; shows: Severity[] | null }[] = [
  { key: 'all', label: 'All', shows: null },
  { key: 'info', label: 'Info', shows: ['INFO'] },
  { key: 'process', label: 'Process', shows: ['STEP'] },
  { key: 'model', label: 'Model', shows: ['MODEL'] },
  { key: 'success', label: 'Success', shows: ['SUCCESS'] },
  { key: 'error', label: 'Error', shows: ['ERROR', 'WARNING'] },
];

export function logText(snapshot: ExecutionSnapshot, log: ExecutionLog): string {
  const name = snapshot.nodes.find((n) => n.id === log.node_id)?.name;
  return name && !log.message.startsWith(name) ? `${name}: ${log.message}` : log.message;
}

export function filterLogs(logs: ExecutionLog[], filter: LogFilter, nodeId: string | null): ExecutionLog[] {
  const shows = LOG_FILTERS.find((f) => f.key === filter)!.shows;
  return logs.filter((l) => (!shows || shows.includes(severity(l))) && (!nodeId || l.node_id === nodeId));
}

export const logLines = (snapshot: ExecutionSnapshot, logs: ExecutionLog[], timestamps: boolean) =>
  logs.map((l) => `${timestamps ? `${formatTime(l.timestamp)} ` : ''}${severity(l).padEnd(7)} ${logText(snapshot, l)}`).join('\n');

export interface Suggestion {
  title: string;
  detail: string;
}

/** Observations from this run's real figures. They point at where to look; none of them promises a saving. */
export function suggestions(snapshot: ExecutionSnapshot, metrics: Metrics): Suggestion[] {
  const out: Suggestion[] = [];
  const priced = metrics.by_agent.some((g) => g.estimated_cost != null);
  const weight = (g: CostGroup) => (priced ? (g.estimated_cost ?? 0) : (g.total_tokens ?? 0));
  const total = metrics.by_agent.reduce((sum, g) => sum + weight(g), 0);
  const top = [...metrics.by_agent].sort((a, b) => weight(b) - weight(a))[0];
  if (top && total > 0 && metrics.by_agent.length > 1) {
    out.push({
      title: `Most ${priced ? 'expensive' : 'token-hungry'} step: ${agentLabel(snapshot, top.key)}`,
      detail: `${Math.round((100 * weight(top)) / total)}% of this run's ${priced ? 'estimated cost' : 'reported tokens'}.`,
    });
  }
  const failed = metrics.calls.filter((c) => c.outcome !== 'success');
  if (failed.length) {
    out.push({
      title: `${failed.length} model call(s) failed and were repeated or replaced`,
      detail: [...new Set(failed.map((c) => `${agentLabel(snapshot, c.agent ?? 'workflow')}: ${c.outcome.replace(/_/g, ' ')}`))].join('; '),
    });
  }
  const revisions = snapshot.orchestration?.revisions ?? 0;
  if (revisions) {
    out.push({
      title: `The quality review sent the draft back ${revisions} time(s)`,
      detail: 'Each revision repeats the writing and review calls. A clearer request often passes the first time.',
    });
  }
  const { input_tokens: input, total_tokens: all } = metrics.totals;
  if (input != null && all && input / all > 0.7) {
    out.push({
      title: `Input is ${Math.round((100 * input) / all)}% of the tokens`,
      detail: 'Shorter conversations (start a new one for a new topic) and fewer attached documents reduce what is sent.',
    });
  }
  const passages = (snapshot.result as unknown as AgentRunResult | null)?.document_references?.passages.length;
  if (passages) {
    out.push({ title: `${passages} document passage(s) were sent to the agents`, detail: 'Attach only the documents this question needs.' });
  }
  for (const m of metrics.models) {
    if (m.context_window && m.largest_input_tokens && m.largest_input_tokens / m.context_window > 0.5) {
      out.push({ title: `${m.model} used over half of its context window`, detail: 'Trim history or documents before it overflows.' });
    }
  }
  return out;
}

export function savingsOf(metrics: Metrics): { amount: number; percent: number | null } | null {
  if (!metrics.alternatives.length) return null;
  const amount = metrics.alternatives.reduce((sum, a) => sum + a.saving, 0);
  const cost = metrics.totals.estimated_cost;
  return { amount, percent: cost ? (100 * amount) / cost : null };
}

/** The model whose window is most used by one request, with that share. */
export function contextUse(metrics: Metrics): { used: number; window: number; model: string } | null {
  const known = metrics.models.filter((m) => m.context_window && m.largest_input_tokens != null);
  const worst = known.sort((a, b) => b.largest_input_tokens! / b.context_window! - a.largest_input_tokens! / a.context_window!)[0];
  return worst ? { used: worst.largest_input_tokens!, window: worst.context_window!, model: worst.model } : null;
}

export const costPer1k = (metrics: Metrics) =>
  metrics.totals.estimated_cost != null && metrics.totals.total_tokens && metrics.totals.priced_calls === metrics.totals.model_calls
    ? (metrics.totals.estimated_cost / metrics.totals.total_tokens) * 1000
    : null;
