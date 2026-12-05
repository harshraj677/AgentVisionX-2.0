'use client';
import Link from 'next/link';

import { agentBars, bucketLabel } from '@/services/usageView';

import { Bars } from '~/components/charts';
import { ConnectionStatus } from '~/components/shell';
import { Empty, ErrorNote, Panel, Skeleton, Stats, Status } from '~/components/ui';
import { averageDuration, outcomesByDay } from '~/lib/executions';
import { formatCount, formatDateTime, formatDuration, shortId, titleCase, tokenText } from '~/lib/format';
import { useDashboard } from '~/lib/queries';

export default function Overview() {
  const d = useDashboard();
  if (d.error) return <ErrorNote error={d.error} onRetry={d.refetch} />;
  if (!d.data) return <Skeleton rows={8} />;
  const { summary, agents, rows, history } = d.data;
  const average = averageDuration(rows);
  const failures = rows.filter((r) => r.status === 'failed').slice(0, 5);
  const timed = rows.filter((r) => r.durationMs != null).slice(0, 20).reverse();
  const used = agents.filter((a) => a.runs > 0).sort((a, b) => b.runs - a.runs);

  return (
    <div className="space-y-4">
      <Stats
        items={[
          { label: 'Executions', value: formatCount(summary.executions.total) },
          { label: 'Successful', value: formatCount(summary.executions.completed) },
          { label: 'Failed', value: formatCount(summary.executions.failed) },
          { label: 'Running now', value: rows.filter((r) => r.status === 'running').length },
          { label: 'Total tokens', value: tokenText(summary.totals.total_tokens, summary.totals.model_calls), note: summary.totals.calls_without_usage ? `${summary.totals.calls_without_usage} call(s) unreported` : undefined },
          { label: 'Average duration', value: formatDuration(average.ms), note: average.count ? `last ${average.count} runs` : undefined },
        ]}
      />
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Executions per day">
          <Bars
            data={outcomesByDay(rows)}
            x="day"
            stacked
            series={[
              { key: 'completed', label: 'Successful', color: 'var(--ok)' },
              { key: 'failed', label: 'Failed', color: 'var(--bad)' },
              { key: 'cancelled', label: 'Cancelled', color: 'var(--muted)' },
            ]}
            empty="Send a message in Chat to record the first execution."
          />
        </Panel>
        <Panel title="Tokens per day (reported by providers)">
          <Bars
            data={history.filter((b) => b.total_tokens != null).map((b) => ({ day: bucketLabel(b.start, 'day'), tokens: b.total_tokens }))}
            x="day"
            series={[{ key: 'tokens', label: 'Tokens', color: 'var(--accent)' }]}
            empty="No provider-reported token usage yet."
            format={formatCount}
          />
        </Panel>
        <Panel title="Latency of recent runs">
          <Bars
            data={timed.map((r) => ({ run: shortId(r.id), seconds: Math.round(r.durationMs! / 100) / 10 }))}
            x="run"
            series={[{ key: 'seconds', label: 'Seconds', color: 'var(--accent)' }]}
            empty="No finished runs yet."
          />
        </Panel>
        <Panel title="Agent activity" action={<Link href="/agents" className="text-accent">All agents</Link>}>
          {used.length ? (
            <table className="data">
              <thead>
                <tr>
                  <th>Agent</th>
                  <th className="num">Runs</th>
                  <th className="num">Failed</th>
                  <th className="num">Tokens</th>
                </tr>
              </thead>
              <tbody>
                {used.map((a) => (
                  <tr key={a.agent_id}>
                    <td>{a.name}</td>
                    <td className="num">{a.runs}</td>
                    <td className="num">{a.failed}</td>
                    <td className="num">{a.uses_model ? (agentBars([a])[0]?.value ?? '—') : 'No model'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Empty title="No agent runs yet" />
          )}
        </Panel>
      </div>
      <div className="grid gap-4 xl:grid-cols-[2fr_1fr]">
        <Panel title="Recent executions" action={<Link href="/executions" className="text-accent">View all</Link>}>
          {rows.length ? (
            <div className="overflow-x-auto">
              <table className="data">
                <thead>
                  <tr>
                    <th>Query</th>
                    <th>Status</th>
                    <th>Started</th>
                    <th className="num">Duration</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.slice(0, 8).map((r) => (
                    <tr key={r.id}>
                      <td className="max-w-md truncate">
                        {r.hasTrace ? (
                          <Link href={`/executions/${r.id}`} className="text-accent">
                            {r.query ?? shortId(r.id)}
                          </Link>
                        ) : (
                          <span className="text-muted">{titleCase(r.workflow)} · {shortId(r.id)}</span>
                        )}
                      </td>
                      <td>
                        <Status value={r.status} />
                      </td>
                      <td className="whitespace-nowrap">{formatDateTime(r.startedAt)}</td>
                      <td className="num">{formatDuration(r.durationMs)}</td>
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
        <div className="space-y-4">
          <Panel title="Backend">
            <div className="px-4 py-3">
              <ConnectionStatus />
            </div>
          </Panel>
          <Panel title="Latest errors">
            {failures.length ? (
              <ul className="divide-y divide-line">
                {failures.map((r) => (
                  <li key={r.id} className="px-4 py-2">
                    <p className="text-bad">{r.error ?? 'Failed (details are no longer held by the server)'}</p>
                    <p className="text-xs text-muted">{formatDateTime(r.startedAt)}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <Empty title="No recent failures" />
            )}
          </Panel>
        </div>
      </div>
    </div>
  );
}
