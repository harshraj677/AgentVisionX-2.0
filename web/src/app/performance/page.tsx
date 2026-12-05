'use client';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';

import { Bars } from '~/components/charts';
import { Input, Labelled, Select } from '~/components/form';
import { Empty, ErrorNote, Panel, Skeleton, Tabs } from '~/components/ui';
import { formatCount, formatDuration, titleCase } from '~/lib/format';
import { lab, percent, type AgentName } from '~/lib/lab';

const COLORS: Record<AgentName, string> = { search: 'var(--accent)', research: 'var(--ok)', analysis: 'var(--warn)', writing: 'var(--ink)', quality: 'var(--muted)' };
type Measure = 'runs' | 'average_duration_ms' | 'average_tokens';
const MEASURES: { key: Measure; label: string }[] = [
  { key: 'runs', label: 'Runs' },
  { key: 'average_duration_ms', label: 'Average duration (s)' },
  { key: 'average_tokens', label: 'Average tokens' },
];
const short = (name: string) => name.replace(' Agent', '');

export default function Performance() {
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [source, setSource] = useState('');
  const [category, setCategory] = useState('');
  const [measure, setMeasure] = useState<Measure>('runs');
  // Date inputs are local days; the "to" day is included.
  const since = from ? new Date(`${from}T00:00:00`).toISOString() : undefined;
  const until = to ? new Date(new Date(`${to}T00:00:00`).getTime() + 86_400_000).toISOString() : undefined;
  const q = useQuery({
    queryKey: ['performance', since, until, source, category],
    queryFn: () => lab.performance({ since, until, source, category }),
    placeholderData: (previous) => previous,
    refetchInterval: 15_000,
  });

  if (q.error && !q.data) return <ErrorNote error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <Skeleton rows={8} />;
  const data = q.data;
  const ran = data.agents.filter((a) => a.runs > 0);
  const trend = [...new Set(data.trend.map((p) => p.day))].map((day) => ({
    day,
    ...Object.fromEntries(
      data.trend.filter((p) => p.day === day).map((p) => {
        const value = p[measure];
        return [p.agent_id, value == null ? undefined : measure === 'average_duration_ms' ? Math.round(value / 100) / 10 : value];
      }),
    ),
  }));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <Labelled label="From"><Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></Labelled>
        <Labelled label="To"><Input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></Labelled>
        <Labelled label="Started from">
          <Select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">Anywhere</option>
            <option value="api">Chat and API</option>
            <option value="playground">Playground</option>
            <option value="evaluation">Evaluations</option>
          </Select>
        </Labelled>
        <Labelled label="Task type (workflow)">
          <Select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All</option>
            {data.categories.map((c) => <option key={c} value={c}>{titleCase(c)}</option>)}
          </Select>
        </Labelled>
      </div>
      <p className="text-xs text-muted">
        {data.executions} finished multi-agent runs match, from server history
        {data.history_since ? ` (recorded since ${data.history_since.slice(0, 10)}` : ' (nothing recorded yet'}
        {data.retention_days ? `, kept ${data.retention_days} days).` : ').'}
        {data.truncated ? ' Only the newest 2000 are included.' : ''} These are counts of what happened, not a measure of answer quality or accuracy.
      </p>
      <Panel title="Comparison">
        <div className="overflow-x-auto">
          <table className="data">
            <thead>
              <tr>
                <th>Agent</th><th className="num">Runs</th><th className="num">Succeeded</th><th className="num">Failed</th><th className="num">Cancelled</th>
                <th className="num">Success rate</th><th className="num">Avg duration</th><th className="num">Avg tokens</th>
                <th className="num">Retries</th><th className="num">Timeouts</th><th className="num">Quality revisions</th><th>Failure reasons</th>
              </tr>
            </thead>
            <tbody>
              {data.agents.map((a) => (
                <tr key={a.agent_id}>
                  <td className="whitespace-nowrap">{a.name}</td>
                  <td className="num">{a.runs}</td>
                  <td className="num">{a.completed}</td>
                  <td className="num">{a.failed}</td>
                  <td className="num">{a.cancelled}</td>
                  <td className="num">{percent(a.success_rate)}</td>
                  <td className="num">{a.average_duration_ms == null ? 'Unavailable' : formatDuration(a.average_duration_ms)}</td>
                  <td className="num" title={a.average_tokens == null ? undefined : `${a.runs_with_tokens} of ${a.runs} runs reported usage`}>
                    {a.average_tokens == null ? (a.agent_id === 'search' ? 'No model' : 'Unavailable') : formatCount(Math.round(a.average_tokens))}
                  </td>
                  <td className="num">{a.retries}</td>
                  <td className="num">{a.timeouts}</td>
                  <td className="num">{a.quality_revisions ?? '—'}</td>
                  <td className="text-xs">{Object.entries(a.failure_reasons).map(([code, n]) => `${code} (${n})`).join(', ') || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="px-4 py-2 text-xs text-muted">
          Success rate is succeeded ÷ (succeeded + failed). Quality revisions: rewrite passes for Writing, rejected drafts for Quality.
        </p>
      </Panel>
      {ran.length ? (
        <>
          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Average duration (seconds)">
              <Bars data={ran.filter((a) => a.average_duration_ms != null).map((a) => ({ agent: short(a.name), seconds: Math.round(a.average_duration_ms! / 100) / 10 }))} x="agent" series={[{ key: 'seconds', label: 'Seconds', color: 'var(--accent)' }]} empty="No timing recorded." />
            </Panel>
            <Panel title="Average tokens per run">
              <Bars data={ran.filter((a) => a.average_tokens != null).map((a) => ({ agent: short(a.name), tokens: Math.round(a.average_tokens!) }))} x="agent" series={[{ key: 'tokens', label: 'Tokens', color: 'var(--accent)' }]} empty="No provider-reported tokens." format={formatCount} />
            </Panel>
          </div>
          <Panel title="Trend by day" action={<Tabs value={measure} options={MEASURES} onChange={setMeasure} />}>
            <Bars data={trend} x="day" series={ran.map((a) => ({ key: a.agent_id, label: short(a.name), color: COLORS[a.agent_id] }))} empty="No runs in this range." />
          </Panel>
        </>
      ) : (
        <Panel><Empty title="No agent runs in this range">Run something in Chat or change the filters.</Empty></Panel>
      )}
    </div>
  );
}
