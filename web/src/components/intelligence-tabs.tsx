'use client';
/** The other five tabs of the execution intelligence panel, and the figures column beside Live Logs. Unknown values are
 *  shown as "Unavailable" with the reason; costs are computed from prices you entered and are labelled as such. */
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, CircleCheck, Pencil } from 'lucide-react';
import Link from 'next/link';
import { useState, type ReactNode } from 'react';

import type { AgentRunResult } from '@/types/agents';
import type { ExecutionSnapshot } from '@/types/execution';

import { formatCount, formatDuration, formatTime } from '~/lib/format';
import { agentLabel, contextUse, costPer1k, finished, savingsOf, severity, suggestions, type Metrics } from '~/lib/intelligence';
import { lab, money } from '~/lib/lab';
import { providersApi } from '~/lib/providers';

import { methodLabel } from './documents-panel';
import { sourcesOf, StepDetails } from './execution-panel';
import { Status } from './ui';
import { StatusIcon } from './workflow-steps';

const UNAVAILABLE = 'Unavailable';
const count = (v: number | null | undefined) => (v == null ? UNAVAILABLE : formatCount(v));
const SHADES = ['var(--accent)', 'color-mix(in srgb, var(--accent) 45%, var(--panel))', 'var(--ok)', 'var(--warn)', 'var(--running)', 'var(--muted)'];

export interface MetricsState {
  data: Metrics | undefined;
  loading: boolean;
}
const why = (m: MetricsState) => (m.loading ? 'Loading…' : 'Usage record unavailable.');

function Card({ title, children, action, className = '' }: { title: ReactNode; children: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <section className={`min-w-0 rounded-md border border-line bg-panel px-2.5 py-1.5 ${className}`}>
      <header className="flex items-center justify-between gap-2">
        <h4 className="text-xs font-semibold">{title}</h4>
        {action}
      </header>
      {children}
    </section>
  );
}

const Estimated = () => <span className="rounded bg-accent-soft px-1.5 py-0.5 text-[10px] font-semibold text-accent">Estimate</span>;

/* ---- cost and tokens ------------------------------------------------------------------------------------------- */

function CostNow({ metrics, snapshot }: { metrics: Metrics; snapshot: ExecutionSnapshot }) {
  const t = metrics.totals;
  const actual = finished(snapshot) ? metrics.actual_cost : null;
  return (
    <Card title="Cost (this execution)">
      <p className="flex flex-wrap items-center gap-2" title="Reported tokens × your prices. Not a provider invoice; web search fees are not included.">
        <span className="text-lg font-semibold tabular-nums text-ok">{money(t.estimated_cost, metrics.currency)}</span>
        <Estimated />
      </p>
      <p className={`flex items-center gap-1.5 rounded px-2 py-0.5 text-xs ${actual == null ? 'bg-subtle text-muted' : 'bg-ok/10 text-ok'}`}>
        {actual == null ? null : <CircleCheck aria-hidden className="size-3.5" />}
        Actual cost: {money(actual, metrics.currency)}
      </p>
      <p className="mt-0.5 text-[11px] leading-4 text-muted">
        {t.estimated_cost == null && t.calls_without_price ? (
          <>
            No price is set for the model used. <Link href="/usage" className="text-accent">Add one in Usage → Cost</Link>.
          </>
        ) : actual == null && finished(snapshot) ? (
          `Needs usage and a price for every call: ${t.calls_without_usage} without usage, ${t.calls_without_price} without a price.`
        ) : (
          'Your prices, not a provider invoice.'
        )}
      </p>
    </Card>
  );
}

function Budget({ metrics }: { metrics: Metrics }) {
  const client = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [period, setPeriod] = useState<'day' | 'week' | 'month'>('day');
  const [amount, setAmount] = useState('');
  const [error, setError] = useState<string | null>(null);
  const budget = ['day', 'week', 'month'].map((p) => metrics.budgets.find((b) => b.period === p)).find(Boolean);
  const save = async () => {
    setError(null);
    try {
      await lab.setBudget({ period, amount: Number(amount), warn_percent: budget?.warn_percent ?? 80 });
      setEditing(false);
      setAmount('');
      await Promise.all([client.invalidateQueries({ queryKey: ['metrics'] }), client.invalidateQueries({ queryKey: ['cost'] })]);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The budget could not be saved.');
    }
  };
  const used = budget?.percent;
  return (
    <Card
      title={budget ? `${budget.period === 'day' ? 'Today' : `This ${budget.period}`} vs budget` : 'Cost vs budget'}
      action={
        <button type="button" onClick={() => setEditing((v) => !v)} className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-md border border-line px-2 py-0.5 text-xs font-medium hover:bg-subtle">
          <Pencil aria-hidden className="size-3" /> {budget ? 'Edit' : 'Set budget'}
        </button>
      }>
      {budget ? (
        <>
          <p className="mt-1 font-semibold tabular-nums">
            <span className={budget.state === 'exceeded' ? 'text-bad' : budget.state === 'ok' ? 'text-ok' : 'text-warn'}>{money(budget.spent, metrics.currency)}</span> / {money(budget.amount, metrics.currency)}
          </p>
          <p className="text-[11px] text-muted">
            {used == null ? 'Cannot be checked: calls have no price or usage.' : `${budget.state === 'unknown' ? 'At least ' : ''}${used}% used (estimate)${budget.unpriced_calls ? `, ${budget.unpriced_calls} calls not counted` : ''}`}
          </p>
          <div aria-hidden className="mt-1 h-1.5 overflow-hidden rounded-full bg-subtle">
            <div className={`h-full ${budget.state === 'exceeded' ? 'bg-bad' : budget.state === 'ok' ? 'bg-ok' : 'bg-warn'}`} style={{ width: `${Math.min(100, used ?? 0)}%` }} />
          </div>
        </>
      ) : (
        <p className="mt-1 text-xs text-muted">No budget set. Budgets only warn; nothing is blocked.</p>
      )}
      {editing ? (
        <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs">
          <select aria-label="Budget period" value={period} onChange={(e) => setPeriod(e.target.value as 'day')} className="rounded-md border border-line bg-panel px-1.5 py-1">
            <option value="day">Day</option>
            <option value="week">Week</option>
            <option value="month">Month</option>
          </select>
          <input aria-label="Budget amount" type="number" min={0} step="any" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder={metrics.currency} className="w-24 rounded-md border border-line bg-bg px-1.5 py-1" />
          <button type="button" disabled={!(Number(amount) > 0)} onClick={() => void save()} className="rounded-md bg-accent px-2 py-1 font-medium text-white disabled:opacity-50 dark:text-black">
            Save
          </button>
        </div>
      ) : null}
      {error ? <p role="alert" className="mt-1 text-xs text-bad">{error}</p> : null}
    </Card>
  );
}

function TotalTokens({ metrics }: { metrics: Metrics }) {
  const { input_tokens: input, output_tokens: output, total_tokens: total } = metrics.totals;
  const share = (v: number | null) => (v != null && total ? `${((100 * v) / total).toFixed(1)}%` : '');
  const other = input != null && output != null && total != null ? total - input - output : 0;
  return (
    <Card title="Total tokens">
      <p className="text-lg font-semibold leading-6 tabular-nums">{count(total)}</p>
      <div aria-hidden className="my-1 flex h-2 overflow-hidden rounded-full bg-subtle">
        {total ? (
          <>
            <div style={{ width: share(input), background: SHADES[0] }} />
            <div style={{ width: share(output), background: SHADES[1] }} />
          </>
        ) : null}
      </div>
      <dl className="text-[11px] leading-4">
        {[
          ['Input tokens', input, SHADES[0]],
          ['Output tokens', output, SHADES[1]],
          ...(other > 0 ? [['Other (thinking)', other, 'var(--line)']] : []),
        ].map(([label, value, color]) => (
          <div key={label as string} className="flex items-center gap-1.5">
            <span aria-hidden className="size-2 shrink-0 rounded-sm" style={{ background: color as string }} />
            <dt className="text-muted">{label}</dt>
            <dd className="ml-auto tabular-nums">
              {count(value as number | null)} <span className="text-muted">{share(value as number | null)}</span>
            </dd>
          </div>
        ))}
      </dl>
      {metrics.totals.calls_without_usage ? <p className="text-[11px] text-warn">{metrics.totals.calls_without_usage} call(s) reported no usage and are not counted.</p> : null}
    </Card>
  );
}

function TokensByAgent({ metrics, snapshot }: { metrics: Metrics; snapshot: ExecutionSnapshot }) {
  const rows = [...metrics.by_agent].sort((a, b) => (b.total_tokens ?? 0) - (a.total_tokens ?? 0));
  const total = rows.reduce((sum, r) => sum + (r.total_tokens ?? 0), 0);
  return (
    <Card title="Token usage by agent">
      {rows.length ? (
        <ul className="mt-1 space-y-0.5 text-[11px] leading-4">
          {rows.map((r) => (
            <li key={r.key} className="grid grid-cols-[minmax(0,5.5rem)_1fr_auto] items-center gap-1.5">
              <span className="truncate" title={agentLabel(snapshot, r.key)}>
                {agentLabel(snapshot, r.key)}
              </span>
              <span aria-hidden className="h-1.5">
                <span className="block h-full rounded-full bg-accent" style={{ width: total ? `${(100 * (r.total_tokens ?? 0)) / total}%` : 0 }} />
              </span>
              <span className="tabular-nums">
                {count(r.total_tokens)}
                {total && r.total_tokens != null ? <span className="text-muted"> ({((100 * r.total_tokens) / total).toFixed(0)}%)</span> : null}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-1 text-xs text-muted">No model calls yet.</p>
      )}
    </Card>
  );
}

function CostBreakdown({ metrics, snapshot }: { metrics: Metrics; snapshot: ExecutionSnapshot }) {
  const rows = metrics.by_agent.filter((r) => r.estimated_cost != null).sort((a, b) => b.estimated_cost! - a.estimated_cost!);
  const total = rows.reduce((sum, r) => sum + r.estimated_cost!, 0);
  let offset = 25; // start at twelve o'clock
  return (
    <Card title="Cost breakdown (estimate)">
      {total > 0 ? (
        <div className="mt-1 flex items-center gap-2">
          <svg viewBox="0 0 42 42" className="size-14 shrink-0" role="img" aria-label={`Estimated cost ${money(total, metrics.currency)} split by agent`}>
            {rows.map((r, i) => {
              const part = (100 * r.estimated_cost!) / total;
              const circle = <circle key={r.key} cx="21" cy="21" r="15.915" fill="none" stroke={SHADES[i % SHADES.length]} strokeWidth="6" strokeDasharray={`${part} ${100 - part}`} strokeDashoffset={offset} />;
              offset -= part;
              return circle;
            })}
          </svg>
          <ul className="min-w-0 flex-1 text-[11px] leading-4">
            {rows.map((r, i) => (
              <li key={r.key} className="flex items-center gap-1" title={`${agentLabel(snapshot, r.key)}: ${((100 * r.estimated_cost!) / total).toFixed(0)}%`}>
                <span aria-hidden className="size-2 shrink-0 rounded-full" style={{ background: SHADES[i % SHADES.length] }} />
                <span className="truncate">{agentLabel(snapshot, r.key).replace(/ Agent$/, '')}</span>
                <span className="ml-auto whitespace-nowrap tabular-nums">{money(r.estimated_cost, metrics.currency)}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <p className="mt-1 text-xs text-muted">Unavailable until the models used have prices.</p>
      )}
    </Card>
  );
}

function Strip({ metrics, snapshot }: { metrics: Metrics; snapshot: ExecutionSnapshot }) {
  const context = contextUse(metrics);
  const saving = savingsOf(metrics);
  const per1k = costPer1k(metrics);
  const models = metrics.models.map((m) => m.model);
  const items: [string, string, string?][] = [
    ['Model used', models.join(', ') || UNAVAILABLE, metrics.models.map((m) => `${m.provider}/${m.model}`).join(', ')],
    ['Execution time', snapshot.duration_ms != null && finished(snapshot) ? formatDuration(snapshot.duration_ms) : 'Running'],
    ['Cost per 1K tokens', per1k == null ? UNAVAILABLE : money(per1k, metrics.currency), 'Estimate'],
    ['Context window', context ? `${((100 * context.used) / context.window).toFixed(1)}% of ${formatCount(context.window)}` : UNAVAILABLE, context ? `Largest single request to ${context.model}` : 'The provider did not report a limit.'],
    ['Optimization potential', saving ? `~${saving.percent == null ? '' : `${saving.percent.toFixed(1)}% `}(${money(saving.amount, metrics.currency)})` : 'None found', 'Estimate from your prices; see Optimization.'],
  ];
  return (
    <dl className="grid grid-cols-2 gap-2 @sm:grid-cols-3 @xl:grid-cols-5">
      {items.map(([label, value, title]) => (
        <div key={label} title={title ? `${value}. ${title}` : value} className="min-w-0 rounded-md border border-line px-2 py-1">
          <dt className="text-[11px] text-muted">{label}</dt>
          <dd className="truncate text-xs font-semibold tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The column beside Live Logs. */
export function Figures({ metrics, snapshot }: { metrics: MetricsState; snapshot: ExecutionSnapshot }) {
  const data = metrics.data;
  if (!data) return <p className="p-3 text-muted">{why(metrics)}</p>;
  return (
    <div className="@container space-y-2 p-2">
      <div className="grid gap-2 @md:grid-cols-2">
        <CostNow metrics={data} snapshot={snapshot} />
        <Budget metrics={data} />
      </div>
      <div className="grid gap-2 @md:grid-cols-2 @xl:grid-cols-3">
        <TotalTokens metrics={data} />
        <TokensByAgent metrics={data} snapshot={snapshot} />
        <CostBreakdown metrics={data} snapshot={snapshot} />
      </div>
      <Strip metrics={data} snapshot={snapshot} />
    </div>
  );
}

function Table({ head, rows, empty }: { head: string[]; rows: ReactNode[][]; empty: string }) {
  if (!rows.length) return <p className="py-2 text-muted">{empty}</p>;
  return (
    <div className="overflow-x-auto">
      <table className="data compact">
        <thead>
          <tr>
            {head.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j} className="tabular-nums">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function CostTab({ metrics, snapshot }: { metrics: MetricsState; snapshot: ExecutionSnapshot }) {
  const data = metrics.data;
  if (!data) return <p className="p-3 text-muted">{why(metrics)}</p>;
  const groups = (list: Metrics['by_agent'], name: (key: string) => string) =>
    list.map((g) => [name(g.key), g.model_calls, count(g.input_tokens), count(g.output_tokens), count(g.total_tokens), `${money(g.estimated_cost, data.currency)}${g.estimated_cost != null && g.priced_calls < g.model_calls ? ' (partial)' : ''}`]);
  const head = ['Calls', 'Input', 'Output', 'Total', 'Est. cost'];
  return (
    <div className="space-y-3 p-3">
      <Figures metrics={metrics} snapshot={snapshot} />
      <div className="grid gap-4 @4xl:grid-cols-2">
        <section>
          <h4 className="font-semibold">By agent</h4>
          <Table head={['Agent', ...head]} rows={groups(data.by_agent, (k) => agentLabel(snapshot, k))} empty="No model calls yet." />
        </section>
        <section>
          <h4 className="font-semibold">By model</h4>
          <Table head={['Model', ...head]} rows={groups(data.by_model, (k) => k)} empty="No model calls yet." />
        </section>
      </div>
      <section>
        <h4 className="font-semibold">Prices and context</h4>
        <Table
          head={['Model', 'Input / 1K', 'Output / 1K', 'Price source', 'Context window', 'Largest request']}
          rows={data.models.map((m) => [
            `${m.provider}/${m.model}`,
            m.input_per_mtok == null ? UNAVAILABLE : money(m.input_per_mtok / 1000, data.currency),
            m.output_per_mtok == null ? UNAVAILABLE : money(m.output_per_mtok / 1000, data.currency),
            m.price_note ?? 'No price set',
            count(m.context_window),
            m.largest_input_tokens == null ? UNAVAILABLE : `${formatCount(m.largest_input_tokens)}${m.context_window ? ` (${((100 * m.largest_input_tokens) / m.context_window).toFixed(1)}%)` : ''}`,
          ])}
          empty="No model calls yet."
        />
      </section>
    </div>
  );
}

/* ---- execution details ----------------------------------------------------------------------------------------- */

export function DetailsTab({ snapshot, step, onStep }: { snapshot: ExecutionSnapshot; step: string | null; onStep: (id: string | null) => void }) {
  const node = snapshot.nodes.find((n) => n.id === step);
  if (node) {
    return (
      <div>
        <button type="button" onClick={() => onStep(null)} className="mx-3 mt-2 inline-flex items-center gap-1 text-xs font-medium text-accent">
          <ArrowLeft aria-hidden className="size-3.5" /> All steps
        </button>
        <StepDetails key={node.id} snapshot={snapshot} node={node} />
      </div>
    );
  }
  const start = Date.parse(snapshot.started_at ?? snapshot.created_at);
  const ends = snapshot.nodes.map((n) => (n.completed_at ? Date.parse(n.completed_at) : start));
  const span = Math.max(snapshot.duration_ms ?? 0, ...ends.map((e) => e - start), 1);
  const problems = snapshot.logs.filter((l) => severity(l) === 'WARNING' || severity(l) === 'ERROR');
  const retries = snapshot.nodes.reduce((sum, n) => sum + Math.max(0, n.attempts - 1), 0);
  return (
    <div className="space-y-3 p-3">
      <p className="flex flex-wrap items-center gap-x-5 gap-y-1">
        <span className="flex items-center gap-1.5">
          Overall: <Status value={snapshot.status} />
        </span>
        <span className="text-muted">Duration {snapshot.duration_ms != null && finished(snapshot) ? formatDuration(snapshot.duration_ms) : 'still running'}</span>
        <span className="text-muted">{retries} retries</span>
        <span className="text-muted">{problems.length} warnings and errors</span>
      </p>
      {snapshot.error ? <p role="alert" className="text-bad">{`${snapshot.error.code}: ${snapshot.error.message}`}</p> : null}
      <Table
        head={['Step', 'Timeline', 'Started', 'Ended', 'Duration', 'Retries', 'Status']}
        rows={snapshot.nodes.map((n) => [
          <button key="n" type="button" onClick={() => onStep(n.id)} className="flex items-center gap-1.5 whitespace-nowrap text-left font-medium hover:text-accent">
            <StatusIcon status={n.status} /> {n.name}
          </button>,
          <span key="t" aria-hidden className="relative block h-2 w-32 rounded bg-subtle @4xl:w-64">
            {n.started_at ? (
              <span
                className={`absolute inset-y-0 rounded ${n.status === 'failed' ? 'bg-bad' : n.status === 'running' ? 'bg-running' : 'bg-accent'}`}
                style={{ left: `${Math.min(99, (100 * Math.max(0, Date.parse(n.started_at) - start)) / span)}%`, width: `max(3px, ${(100 * (n.duration_ms ?? 0)) / span}%)` }}
              />
            ) : null}
          </span>,
          n.started_at ? formatTime(n.started_at) : '—',
          n.completed_at ? formatTime(n.completed_at) : '—',
          n.duration_ms == null ? '—' : formatDuration(n.duration_ms),
          Math.max(0, n.attempts - 1),
          <Status key="s" value={n.status} />,
        ])}
        empty="No steps yet."
      />
      <section>
        <h4 className="font-semibold">Errors and warnings</h4>
        {problems.length ? (
          <ul className="mt-1 space-y-0.5 font-mono text-xs">
            {problems.map((l) => (
              <li key={l.id} className={l.level === 'ERROR' ? 'text-bad' : 'text-warn'}>
                <span className="text-muted">{formatTime(l.timestamp)}</span> {l.message}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted">None reported.</p>
        )}
      </section>
    </div>
  );
}

/* ---- model and provider ---------------------------------------------------------------------------------------- */

export function ModelTab({ metrics, snapshot }: { metrics: MetricsState; snapshot: ExecutionSnapshot }) {
  const providers = useQuery({ queryKey: ['providers'], queryFn: providersApi.list, retry: false });
  const data = metrics.data;
  const calls = data?.calls ?? [];
  const agents = [...new Set(calls.map((c) => c.agent ?? 'workflow'))];
  const average = (values: (number | null)[]) => {
    const known = values.filter((v): v is number => v != null);
    return known.length ? formatDuration(known.reduce((a, b) => a + b, 0) / known.length) : UNAVAILABLE;
  };
  const configured = (agent: string) => {
    const policy = providers.data?.agents.find((a) => a.agent_id === agent)?.policy;
    const named = (p: string | null | undefined, m: string | null | undefined) => (p ? `${p}${m ? `/${m}` : ''}` : null);
    const primary = named(policy?.primary_provider, policy?.primary_model);
    const backup = named(policy?.backup_provider, policy?.backup_model);
    return primary || backup ? `${primary ?? 'default'}${backup ? `, backup ${backup}` : ''}` : providers.data ? 'Default order' : UNAVAILABLE;
  };
  const fallbacks = calls.filter((c) => c.fallback_reason);
  const used = [...new Set(calls.filter((c) => c.outcome === 'success').map((c) => `${c.provider}/${c.model}`))];
  return (
    <div className="space-y-3 p-3">
      <p>
        <span className="text-muted">Selected provider / model: </span>
        <span className="font-semibold">{used.join(', ') || (metrics.loading ? 'Loading…' : UNAVAILABLE)}</span>
      </p>
      <section>
        <h4 className="font-semibold">By agent</h4>
        <Table
          head={['Agent', 'Model used', 'Configured', 'Calls', 'Failed', 'Average latency', 'Tokens']}
          rows={agents.map((a) => {
            const mine = calls.filter((c) => (c.agent ?? 'workflow') === a);
            const tokens = data?.by_agent.find((g) => g.key === a)?.total_tokens;
            return [
              agentLabel(snapshot, a),
              [...new Set(mine.map((c) => `${c.provider}/${c.model}`))].join(', '),
              configured(a),
              mine.length,
              mine.filter((c) => c.outcome !== 'success').length,
              average(mine.filter((c) => c.outcome === 'success').map((c) => c.latency_ms)),
              count(tokens),
            ];
          })}
          empty={metrics.loading ? 'Loading…' : 'No model calls were recorded.'}
        />
      </section>
      <div className="grid gap-4 @4xl:grid-cols-2">
        <section>
          <h4 className="font-semibold">Provider availability (now)</h4>
          <Table
            head={['Provider', 'Model', 'Role', 'State']}
            rows={(providers.data?.providers ?? []).map((p) => [
              p.label,
              p.model ?? '—',
              p.role === 'none' ? '—' : p.role,
              p.available ? <span key="s" className="text-ok">Available</span> : <span key="s" className="text-muted">{p.unavailable_reason ?? 'Unavailable'}</span>,
            ])}
            empty={providers.isLoading ? 'Loading…' : 'Provider status is unavailable.'}
          />
        </section>
        <section>
          <h4 className="font-semibold">Fallback history (this execution)</h4>
          <Table
            head={['Time', 'Agent', 'Backup used', 'Because']}
            rows={fallbacks.map((c) => [formatTime(c.ts), agentLabel(snapshot, c.agent ?? 'workflow'), `${c.provider}/${c.model}`, c.fallback_reason])}
            empty="No backup model was needed."
          />
        </section>
      </div>
    </div>
  );
}

/* ---- optimization ---------------------------------------------------------------------------------------------- */

export function OptimizationTab({ metrics, snapshot }: { metrics: MetricsState; snapshot: ExecutionSnapshot }) {
  const data = metrics.data;
  if (!data) return <p className="p-3 text-muted">{why(metrics)}</p>;
  const found = suggestions(snapshot, data);
  const saving = savingsOf(data);
  return (
    <div className="space-y-3 p-3">
      <p className="text-xs text-muted">These are estimates from this run&apos;s figures, not guaranteed savings. A cheaper model may answer worse or use a different number of tokens.</p>
      <section>
        <h4 className="font-semibold">Cheaper model alternatives {saving ? <span className="font-normal text-ok">· up to about {money(saving.amount, data.currency)} on a run like this</span> : null}</h4>
        <Table
          head={['Agent', 'Used', 'Alternative', 'Cost now (est.)', 'With alternative (est.)', 'Difference']}
          rows={data.alternatives.map((a) => [agentLabel(snapshot, a.agent), a.from_model, a.to_model, money(a.current_cost, data.currency), money(a.alternative_cost, data.currency), money(a.saving, data.currency)])}
          empty={data.totals.estimated_cost == null ? 'Add prices in Usage → Cost to compare models.' : 'No other usable model with a lower configured price.'}
        />
      </section>
      <section>
        <h4 className="font-semibold">Observations</h4>
        {found.length ? (
          <ul className="mt-1 space-y-1.5">
            {found.map((s) => (
              <li key={s.title} className="rounded-md border border-line px-3 py-1.5">
                <p className="font-medium">{s.title}</p>
                <p className="text-xs text-muted">{s.detail}</p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted">Nothing stands out in this run.</p>
        )}
      </section>
    </div>
  );
}

/* ---- sources --------------------------------------------------------------------------------------------------- */

export function SourcesTab({ snapshot }: { snapshot: ExecutionSnapshot }) {
  const web = sourcesOf(snapshot);
  const documents = (snapshot.result as unknown as AgentRunResult | null)?.document_references?.passages ?? [];
  if (!web.length && !documents.length) {
    return <p className="p-3 text-muted">{finished(snapshot) ? 'This execution used no web sources or documents.' : 'No sources yet.'}</p>;
  }
  return (
    <div className="space-y-3 p-3">
      {web.length ? (
        <section>
          <h4 className="font-semibold">Web search results (Tavily)</h4>
          <ol className="mt-1 divide-y divide-line">
            {web.map((s) => (
              <li key={s.id} className="py-1.5">
                <p className="break-words font-medium">
                  <span className="text-muted">[{s.id}]</span> {s.title}
                </p>
                {/^https?:\/\//i.test(s.url) ? (
                  <a href={s.url} target="_blank" rel="noopener noreferrer" className="break-all text-xs text-accent">
                    {s.url}
                  </a>
                ) : (
                  <p className="break-all text-xs text-muted">{s.url}</p>
                )}
                <p className="text-xs text-muted">
                  Relevance {s.score == null ? 'unavailable' : s.score.toFixed(2)} · {s.cited === undefined ? 'citation status unavailable' : s.cited ? 'cited' : 'not cited'}
                  {s.flags.includes('possible_prompt_injection') ? ' · instruction-like text removed' : ''}
                </p>
              </li>
            ))}
          </ol>
        </section>
      ) : null}
      {documents.length ? (
        <section>
          <h4 className="font-semibold">Document references</h4>
          <ol className="mt-1 divide-y divide-line">
            {documents.map((p) => (
              <li key={p.ref} className="py-1.5">
                <p className="break-words font-medium">
                  <span className="text-muted">[{p.ref}]</span> {p.filename}
                  {p.page_number ? `, page ${p.page_number}` : ''}
                </p>
                <p className="text-xs text-muted">
                  {methodLabel(p.extraction_method, p.filename)} · {p.cited ? 'cited' : 'not cited'}
                </p>
                {p.excerpt ? <p className="text-xs">{p.excerpt}</p> : null}
              </li>
            ))}
          </ol>
        </section>
      ) : null}
    </div>
  );
}
