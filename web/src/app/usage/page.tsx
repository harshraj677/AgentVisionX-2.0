'use client';
import { useState } from 'react';

import { agentBars, bucketLabel, missingNote, quotaView } from '@/services/usageView';
import type { UsageBucketSize } from '@/types/usage';

import { Bars } from '~/components/charts';
import { Cost } from '~/components/cost';
import { Empty, ErrorNote, Panel, Skeleton, Stats, Tabs } from '~/components/ui';
import { formatCount, tokenText } from '~/lib/format';
import { useAgentsData, useHistory, useSummary } from '~/lib/queries';

const PERIODS: { key: UsageBucketSize; label: string }[] = [
  { key: 'day', label: 'Daily' },
  { key: 'week', label: 'Weekly' },
  { key: 'month', label: 'Monthly' },
];

type View = 'tokens' | 'cost';
const VIEWS: { key: View; label: string }[] = [
  { key: 'tokens', label: 'Tokens and quota' },
  { key: 'cost', label: 'Estimated cost' },
];

export default function Usage() {
  const [view, setView] = useState<View>('tokens');
  return (
    <div className="space-y-4">
      <Tabs value={view} options={VIEWS} onChange={setView} />
      {view === 'tokens' ? <Tokens /> : <Cost />}
    </div>
  );
}

function Tokens() {
  const [bucket, setBucket] = useState<UsageBucketSize>('day');
  const summary = useSummary();
  const agents = useAgentsData();
  const history = useHistory(bucket);
  const failed = [summary, agents].find((q) => q.error && !q.data);
  if (failed) return <ErrorNote error={failed.error} onRetry={() => void failed.refetch()} />;
  if (!summary.data || !agents.data) return <Skeleton rows={8} />;
  const s = summary.data;
  const t = s.totals;
  const reported = (history.data?.buckets ?? []).filter((b) => b.total_tokens != null);

  return (
    <div className="space-y-4">
      <Stats
        items={[
          { label: 'Total tokens', value: tokenText(t.total_tokens, t.model_calls) },
          { label: 'Input tokens', value: tokenText(t.input_tokens, t.model_calls) },
          { label: 'Output tokens', value: tokenText(t.output_tokens, t.model_calls) },
          { label: 'Model calls', value: formatCount(t.model_calls) },
          { label: 'Executions', value: formatCount(s.executions.total), note: `${s.executions.completed} ok · ${s.executions.failed} failed` },
          { label: 'Rate-limit refusals', value: formatCount(s.rate_limit_errors) },
        ]}
      />
      {missingNote(t) ? <p className="text-warn">{missingNote(t)}</p> : null}
      <p className="text-xs text-muted">
        Token figures are those the providers reported for this application's own calls
        {s.tracking_since ? `, counted since ${s.tracking_since.slice(0, 10)}` : ''}.
        {s.persistence === 'memory' ? ' The server is keeping them in memory only; they are lost on restart.' : ''}
      </p>

      <Panel title="Tokens over time" action={<Tabs value={bucket} options={PERIODS} onChange={setBucket} />}>
        {history.error ? (
          <ErrorNote error={history.error} />
        ) : history.data ? (
          <Bars
            data={reported.map((b) => ({ period: bucketLabel(b.start, bucket), input: b.input_tokens ?? 0, output: b.output_tokens ?? 0 }))}
            x="period"
            stacked
            series={[
              { key: 'input', label: 'Input', color: 'var(--accent)' },
              { key: 'output', label: 'Output', color: 'var(--muted)' },
            ]}
            empty="No provider-reported token usage yet."
            format={formatCount}
          />
        ) : (
          <Skeleton />
        )}
      </Panel>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Tokens by agent">
          <table className="data">
            <thead>
              <tr>
                <th>Agent</th>
                <th>Share of largest</th>
                <th className="num">Tokens</th>
              </tr>
            </thead>
            <tbody>
              {agentBars(agents.data.usage).map((b) => (
                <tr key={b.key}>
                  <td>{b.label}</td>
                  <td className="w-1/2">
                    <div aria-hidden className="mt-1.5 h-2 rounded bg-subtle">
                      <div className="h-2 rounded bg-accent" style={{ width: `${Math.round(b.size * 100)}%` }} />
                    </div>
                  </td>
                  <td className="num">{b.value}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
        <Panel title="By model">
          {s.models.length ? (
            <table className="data">
              <thead>
                <tr>
                  <th>Provider / model</th>
                  <th className="num">Calls</th>
                  <th className="num">Tokens</th>
                </tr>
              </thead>
              <tbody>
                {s.models.map((m) => (
                  <tr key={`${m.provider}/${m.model}`}>
                    <td>
                      {m.provider} / {m.model}
                    </td>
                    <td className="num">{m.model_calls}</td>
                    <td className="num">{tokenText(m.total_tokens, m.model_calls)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty title="No model calls yet" />
          )}
        </Panel>
      </div>

      <Panel title="Quota and limits">
        <table className="data">
          <thead>
            <tr>
              <th>What</th>
              <th>Figures</th>
              <th>Explanation</th>
            </tr>
          </thead>
          <tbody>
            {s.quota.map((q) => {
              const view = quotaView(q);
              return (
                <tr key={q.provider}>
                  <td>Provider quota: {view.title}</td>
                  <td>{view.figures ?? 'Unavailable'}</td>
                  <td className="text-muted">{view.message}</td>
                </tr>
              );
            })}
            <tr>
              <td>Provider rate limits</td>
              <td>Unavailable</td>
              <td className="text-muted">Providers do not report their limits to this app. {s.rate_limit_errors} calls were refused for rate limiting.</td>
            </tr>
            <tr>
              <td>Remaining application allowance</td>
              <td>Not supported</td>
              <td className="text-muted">The application has no token budget, so there is no balance to show.</td>
            </tr>
          </tbody>
        </table>
      </Panel>
    </div>
  );
}
