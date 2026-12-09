'use client';
import { Activity, CheckCircle2, ChevronRight, Clock, Coins, Loader2, Search, Sparkles, FileText, PenLine, ShieldCheck, XCircle, type LucideIcon } from 'lucide-react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useMemo, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

import { Bars, Trend } from '~/components/charts';
import { useHealth, useHeaderSlots } from '~/components/shell';
import { Empty, ErrorNote, Panel, Skeleton, Status } from '~/components/ui';
import { averageDuration, outcomesByDay } from '~/lib/executions';
import { formatCount, formatDateTime, formatDuration, shortId, titleCase } from '~/lib/format';
import { change, inRange, mayBeTruncated, RANGES, rangeMs, RECORDED_LIMIT, agentActivity, tokensInRange, type RangeKey } from '~/lib/overview';
import { useAgentsData, useExecutions, useHistory, useReady, useSummary } from '~/lib/queries';
import { bucketLabel } from '@/services/usageView';

const AGENT_ICONS: Record<string, LucideIcon> = { search: Search, research: FileText, analysis: Sparkles, writing: PenLine, quality: ShieldCheck };
const RANGE_NOTE: Record<RangeKey, string> = { '24h': 'last 24 hours', '7d': 'last 7 days', '30d': 'last 30 days', all: 'all time' };

function Delta({ value, goodWhenUp }: { value: number | null; goodWhenUp: boolean }) {
  if (value == null) return null;
  const up = value > 0;
  const good = value === 0 ? null : up === goodWhenUp;
  return (
    <span className={`text-xs tabular-nums ${good == null ? 'text-muted' : good ? 'text-ok' : 'text-bad'}`}>
      {up ? '+' : ''}
      {value.toFixed(1)}% vs previous period
    </span>
  );
}

function Kpi({ icon: Icon, label, value, children, tone = 'text-muted' }: { icon: LucideIcon; label: string; value: ReactNode; children?: ReactNode; tone?: string }) {
  return (
    <div className="min-w-0 rounded-lg border border-line bg-panel px-4 py-3">
      <dt className="flex items-center gap-2 text-xs text-muted">
        <Icon aria-hidden className={`size-4 shrink-0 ${tone}`} />
        <span className="truncate">{label}</span>
      </dt>
      <dd className="mt-1.5 text-2xl font-semibold tabular-nums leading-none">{value}</dd>
      <dd className="mt-1.5 min-h-4 text-xs text-muted">{children}</dd>
    </div>
  );
}

type Level = 'Healthy' | 'Degraded' | 'Unavailable' | 'Not Configured' | 'Configured';
const LEVEL_DOT: Record<Level, string> = { Healthy: 'bg-ok', Degraded: 'bg-warn', Unavailable: 'bg-bad', 'Not Configured': 'bg-muted', Configured: 'bg-ok/50' };

function SystemStatus() {
  const health = useHealth();
  const ready = useReady();
  const h = health.data;
  const rows: { name: string; level: Level; detail: string }[] = [];
  if (health.error) rows.push({ name: 'Backend API', level: 'Unavailable', detail: 'The health check did not answer.' });
  else if (!h) rows.push({ name: 'Backend API', level: 'Degraded', detail: 'Checking…' });
  else {
    rows.push({ name: 'Backend API', level: 'Healthy', detail: `Health check answered (v${h.version})` });
    if (h.privacy) rows.push({ name: 'Privacy detector', level: h.privacy.ready ? 'Healthy' : 'Unavailable', detail: h.privacy.ready ? 'Loaded and ready' : 'Not ready; messages cannot be checked' });
    if (ready.data?.database) {
      const db = ready.data.database;
      rows.push({ name: 'Vector store (documents)', level: db === 'ok' ? 'Healthy' : db === 'not_configured' ? 'Not Configured' : db === 'not_migrated' ? 'Degraded' : 'Unavailable', detail: db === 'ok' ? 'Database reachable' : db === 'not_migrated' ? 'Reachable, but not migrated' : db === 'unavailable' ? 'Database unreachable' : 'No database configured' });
    }
    if (h.research) rows.push({ name: 'Web search (Tavily)', level: h.research.configured ? 'Configured' : 'Not Configured', detail: h.research.configured ? 'Key present; not probed' : 'No API key' });
    const providers = Object.entries(h.providers ?? {});
    for (const [name, on] of providers) rows.push({ name: `Model provider: ${titleCase(name)}`, level: on ? 'Configured' : 'Not Configured', detail: on ? 'Key present; not probed' : 'No API key' });
  }
  return (
    <Panel title="System Status">
      <ul className="divide-y divide-line">
        {rows.map((r) => (
          <li key={r.name} className="flex items-center justify-between gap-3 px-4 py-2.5">
            <div className="min-w-0">
              <p className="truncate font-medium">{r.name}</p>
              <p className="truncate text-xs text-muted">{r.detail}</p>
            </div>
            <span className="inline-flex shrink-0 items-center gap-1.5 text-xs">
              <span aria-hidden className={`size-2 rounded-full ${LEVEL_DOT[r.level]}`} />
              {r.level}
            </span>
          </li>
        ))}
      </ul>
      <p className="border-t border-line px-4 py-2 text-xs text-muted">Healthy means a live check passed. Configured means a key is present but no request was made to the service.</p>
    </Panel>
  );
}

export default function Overview() {
  const router = useRouter();
  const slots = useHeaderSlots();
  const [range, setRange] = useState<RangeKey>('7d');
  const summary = useSummary();
  const agents = useAgentsData();
  const executions = useExecutions();
  const history = useHistory('day', 90);
  const all = [summary, agents, executions, history];
  const failure = all.find((q) => q.error && !q.data);

  const view = useMemo(() => {
    if (!summary.data || !agents.data || !executions.data || !history.data) return null;
    const now = Date.now();
    const rows = executions.data.rows;
    const recorded = executions.data.recorded.length;
    const ms = rangeMs(range);
    const scoped = inRange(rows, range, now);
    const before = inRange(rows, range, now, true);
    const truncated = ms != null && mayBeTruncated(rows, recorded, now - ms);
    const prevTruncated = ms != null && mayBeTruncated(rows, recorded, now - 2 * ms);
    const tokens = tokensInRange(history.data.buckets, range, now);
    const count = (list: typeof rows, s?: string) => list.filter((r) => !s || r.status === s).length;
    const t = summary.data.totals;
    const all = range === 'all';
    const total = all ? summary.data.executions.total : count(scoped);
    const ok = all ? summary.data.executions.completed : count(scoped, 'completed');
    const bad = all ? summary.data.executions.failed : count(scoped, 'failed');
    const comparable = !all && !truncated && !prevTruncated && before.length > 0;
    return {
      rows,
      scoped,
      total,
      ok,
      bad,
      running: rows.filter((r) => r.status === 'running').length,
      truncated,
      deltaTotal: comparable ? change(total, before.length) : null,
      deltaBad: comparable ? change(bad, count(before, 'failed')) : null,
      tokenTotal: all ? t.total_tokens : tokens.total,
      unreported: all ? t.calls_without_usage : tokens.unreportedCalls,
      calls: all ? t.model_calls : tokens.calls,
      average: averageDuration(scoped),
      buckets: tokens.buckets,
      activity: agentActivity(agents.data.registry, agents.data.usage, scoped, range),
    };
  }, [summary.data, agents.data, executions.data, history.data, range]);

  const picker = (
    <label className="flex items-center gap-2 text-xs text-muted">
      <span className="sr-only sm:not-sr-only">Date range</span>
      <select aria-label="Date range" value={range} onChange={(e) => setRange(e.target.value as RangeKey)} className="h-8 rounded-md border border-line bg-panel px-2 text-ink">
        {RANGES.map((r) => (
          <option key={r.key} value={r.key}>
            {r.label}
          </option>
        ))}
      </select>
    </label>
  );
  const header = slots.trailing ? createPortal(picker, slots.trailing) : <div className="flex justify-end">{picker}</div>;

  if (failure) return <>{header}<ErrorNote error={failure.error} onRetry={() => all.forEach((q) => void q.refetch())} /></>;
  if (!view) return <>{header}<Skeleton rows={8} /></>;

  const { scoped } = view;
  const timed = scoped.filter((r) => r.durationMs != null).slice(0, 20).reverse();
  const recent = view.rows.slice(0, 5);
  const rate = (n: number) => (view.total ? `${((n / view.total) * 100).toFixed(1)}% of executions` : undefined);
  const shared = view.activity.reduce((n, a) => n + a.runs, 0);

  return (
    <div className="space-y-4">
      {header}
      {view.truncated ? (
        <p role="note" className="rounded-md border border-line bg-subtle px-3 py-2 text-xs text-muted">
          Only the latest {RECORDED_LIMIT} recorded executions are available, so counts for this range may be incomplete. Token totals come from the daily usage record and are not affected.
        </p>
      ) : null}
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Kpi icon={Activity} label="Executions" value={formatCount(view.total)} tone="text-accent">
          {view.deltaTotal != null ? <Delta value={view.deltaTotal} goodWhenUp /> : RANGE_NOTE[range]}
        </Kpi>
        <Kpi icon={CheckCircle2} label="Successful" value={formatCount(view.ok)} tone="text-ok">
          {rate(view.ok) ?? 'No executions'}
        </Kpi>
        <Kpi icon={XCircle} label="Failed" value={formatCount(view.bad)} tone="text-bad">
          {view.deltaBad != null ? <Delta value={view.deltaBad} goodWhenUp={false} /> : (rate(view.bad) ?? 'No executions')}
        </Kpi>
        <Kpi icon={Loader2} label="Running Now" value={view.running} tone="text-running">
          Live, any date range
        </Kpi>
        <Kpi icon={Coins} label="Total Tokens" value={view.tokenTotal == null ? 'Unavailable' : formatCount(view.tokenTotal)} tone="text-accent">
          {view.unreported ? `${view.unreported} of ${view.calls} calls unreported` : view.calls ? 'Provider-reported' : 'No model calls'}
        </Kpi>
        <Kpi icon={Clock} label="Average Duration" value={formatDuration(view.average.ms)} tone="text-warn">
          {view.average.count ? `${RANGE_NOTE[range]}, ${view.average.count} runs` : 'Unavailable'}
        </Kpi>
      </dl>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Panel title="Executions per Day">
          <Bars
            data={outcomesByDay(scoped)}
            x="day"
            stacked
            series={[
              { key: 'completed', label: 'Successful', color: 'var(--ok)' },
              { key: 'failed', label: 'Failed', color: 'var(--bad)' },
              { key: 'cancelled', label: 'Cancelled', color: 'var(--muted)' },
            ]}
            empty="No finished executions in this range."
          />
        </Panel>
        <Panel title="Tokens per Day">
          <Trend
            area
            data={view.buckets.filter((b) => b.total_tokens != null).map((b) => ({ day: bucketLabel(b.start, 'day'), tokens: b.total_tokens as number }))}
            x="day"
            y="tokens"
            label="Tokens"
            format={formatCount}
            empty="No provider-reported token usage in this range."
          />
          {view.buckets.some((b) => b.total_tokens == null && b.model_calls > 0) ? <p className="px-4 pb-3 text-xs text-muted">Days where the provider reported no usage are left out, not shown as zero.</p> : null}
        </Panel>
        <Panel title="Latency of Recent Runs">
          <Trend
            data={timed.map((r) => ({ run: new Date(r.startedAt).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }), id: r.id, seconds: Math.round(r.durationMs! / 100) / 10 }))}
            x="run"
            y="seconds"
            label="Seconds"
            format={(v) => `${v}s`}
            tip={(row) => `${row.id} · ${row.seconds}s`}
            empty="No finished runs in this range."
          />
        </Panel>
        <Panel title="Agent Activity" action={<Link href="/activity" className="text-xs font-medium text-accent">All Agents</Link>}>
          <div className="overflow-x-auto">
            <table className="data">
              <thead>
                <tr>
                  <th>Agent</th>
                  <th className="num">Runs</th>
                  <th className="num">Failed</th>
                  <th className="num">Tokens</th>
                  <th className="num">Share</th>
                </tr>
              </thead>
              <tbody>
                {view.activity.map((a) => {
                  const Icon = AGENT_ICONS[a.id] ?? Activity;
                  return (
                    <tr key={a.id}>
                      <td>
                        <span className="inline-flex items-center gap-2">
                          <Icon aria-hidden className="size-4 text-accent" />
                          {a.name}
                        </span>
                      </td>
                      <td className="num">{a.runs}</td>
                      <td className="num">{a.failed ?? 'Unavailable'}</td>
                      <td className="num">{!a.usesModel ? 'No model' : a.tokens != null ? formatCount(a.tokens) : 'Unavailable'}</td>
                      <td className="num">
                        {a.share != null ? (
                          <span className="inline-flex items-center justify-end gap-2">
                            <span aria-hidden className="h-1.5 w-14 overflow-hidden rounded-full bg-line">
                              <span className="block h-full rounded-full bg-accent" style={{ width: `${a.share}%` }} />
                            </span>
                            {a.share.toFixed(0)}%
                          </span>
                        ) : (
                          '—'
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="border-t border-line px-4 py-2 text-xs text-muted">
            {range === 'all' ? 'Totals since tracking began.' : 'For a shorter range, runs counts the executions each agent took part in; failures and tokens per agent are only recorded as all-time totals.'}
            {shared === 0 ? ' No agent has run yet.' : ''}
          </p>
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel title="Recent Executions" action={<Link href="/activity" className="text-xs font-medium text-accent">View All</Link>}>
          {recent.length ? (
            <div className="overflow-x-auto">
              <table className="data">
                <thead>
                  <tr>
                    <th>Query</th>
                    <th>Status</th>
                    <th>Started</th>
                    <th className="num">Duration</th>
                    <th className="num">Tokens</th>
                  </tr>
                </thead>
                <tbody>
                  {recent.map((r) => (
                    <tr key={r.id} className={r.hasTrace ? 'cursor-pointer hover:bg-subtle' : ''} onClick={r.hasTrace ? () => router.push(`/executions/${r.id}`) : undefined}>
                      <td className="max-w-md truncate">
                        {r.hasTrace ? (
                          <Link href={`/executions/${r.id}`} className="inline-flex items-center gap-1 text-accent" onClick={(e) => e.stopPropagation()}>
                            {r.query ?? shortId(r.id)}
                            <ChevronRight aria-hidden className="size-3.5" />
                          </Link>
                        ) : (
                          <span className="text-muted" title="The trace is no longer held by the server">{titleCase(r.workflow)} · {shortId(r.id)}</span>
                        )}
                      </td>
                      <td>
                        <Status value={r.status} />
                      </td>
                      <td className="whitespace-nowrap">{formatDateTime(r.startedAt)}</td>
                      <td className="num">{formatDuration(r.durationMs)}</td>
                      <td className="num">{r.tokens != null ? formatCount(r.tokens) : 'Unavailable'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty title="No executions yet">
              <Link href="/chat" className="text-accent">
                Ask a question in Chat
              </Link>
            </Empty>
          )}
        </Panel>
        <SystemStatus />
      </div>
    </div>
  );
}
