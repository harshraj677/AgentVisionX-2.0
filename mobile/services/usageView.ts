/** Pure view models for the usage dashboard (no React Native imports). Nothing is estimated: a missing figure is shown
 *  as unavailable, and a percentage only exists when the provider gave a limit. */
import { formatDuration } from '@/services/executionState';
import type { AgentInfo, AgentUsage, ProviderQuota, TokenTotals, UsageBucket, UsageBucketSize } from '@/types/usage';

export const formatCount = (n: number): string => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ',');

export function tokenText(value: number | null | undefined, calls: number): string {
  if (value != null) return formatCount(value);
  return calls > 0 ? 'Unavailable' : 'No calls yet';
}

export const missingNote = (t: Pick<TokenTotals, 'calls_without_usage' | 'model_calls'>): string | null =>
  t.calls_without_usage > 0
    ? `${t.calls_without_usage} of ${t.model_calls} model calls reported no usage and are not included in the totals.`
    : null;

export function quotaView(q: ProviderQuota) {
  const known = q.available && q.used != null && q.limit != null && q.limit > 0;
  return {
    title: q.provider === 'tavily' ? 'Tavily (web search)' : q.provider === 'gemini' ? 'Gemini' : q.provider,
    figures: known ? `${formatCount(q.used!)} of ${formatCount(q.limit!)} ${q.unit ?? ''} used · ${formatCount(q.remaining ?? 0)} remaining` : null,
    fraction: known ? Math.min(1, q.used! / q.limit!) : null,
    message: q.message,
  };
}

export function agentCards(usage: AgentUsage[], registry: AgentInfo[]) {
  return usage.map((u) => {
    const info = registry.find((a) => a.id === u.agent_id);
    return {
      id: u.agent_id,
      name: u.name,
      purpose: info?.purpose ?? 'Chooses which agents handle each request.',
      description: info?.description ?? null,
      model: !info ? null : info.models.length ? `${info.provider} · ${info.models.join(', ')}` : (info.provider ?? 'Not configured'),
      enabled: info ? info.enabled : null,
      disabledReason: info?.disabled_reason ?? null,
      runs: u.runs,
      outcome: u.runs ? `${u.succeeded} succeeded · ${u.failed} failed${u.cancelled ? ` · ${u.cancelled} cancelled` : ''}` : 'No runs yet',
      averageTime: u.average_duration_ms == null ? '—' : formatDuration(u.average_duration_ms),
      usesModel: u.uses_model,
      input: tokenText(u.input_tokens, u.model_calls),
      output: tokenText(u.output_tokens, u.model_calls),
      total: tokenText(u.total_tokens, u.model_calls),
      note: missingNote(u),
    };
  });
}

export interface Bar {
  key: string;
  label: string;
  value: string;
  /** 0..1 of the largest bar. */
  size: number;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function bucketLabel(start: string, size: UsageBucketSize): string {
  const [year, month, day] = start.split('-').map(Number);
  const name = MONTHS[month - 1] ?? start;
  if (size === 'month') return `${name} ${year}`;
  return size === 'week' ? `Week of ${day} ${name}` : `${day} ${name}`;
}

const scaled = (rows: { key: string; label: string; raw: number | null; value: string }[]): Bar[] => {
  const max = Math.max(1, ...rows.map((r) => r.raw ?? 0));
  return rows.map((r) => ({ key: r.key, label: r.label, value: r.value, size: (r.raw ?? 0) / max }));
};

export const historyBars = (buckets: UsageBucket[], size: UsageBucketSize): Bar[] =>
  scaled(
    buckets.map((b) => ({
      key: b.start,
      label: bucketLabel(b.start, size),
      raw: b.total_tokens,
      value: `${tokenText(b.total_tokens, b.model_calls)}${b.calls_without_usage ? ' (partial)' : ''} · ${b.executions} run${b.executions === 1 ? '' : 's'}`,
    })),
  );

export const agentBars = (usage: AgentUsage[]): Bar[] =>
  scaled(
    usage
      .filter((u) => u.uses_model)
      .map((u) => ({ key: u.agent_id, label: u.name, raw: u.total_tokens, value: tokenText(u.total_tokens, u.model_calls) })),
  );
