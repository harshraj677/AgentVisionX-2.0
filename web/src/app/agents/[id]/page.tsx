'use client';
import Link from 'next/link';
import { useParams } from 'next/navigation';

import { agentCards } from '@/services/usageView';

import { Empty, ErrorNote, Field, Panel, Skeleton, Stats, Status } from '~/components/ui';
import { formatDateTime, formatDuration, shortId } from '~/lib/format';
import { useAgentsData, useExecutions } from '~/lib/queries';

export default function AgentDetail() {
  const { id } = useParams<{ id: string }>();
  const agents = useAgentsData();
  const executions = useExecutions();
  if (agents.error && !agents.data) return <ErrorNote error={agents.error} onRetry={() => void agents.refetch()} />;
  if (!agents.data) return <Skeleton rows={6} />;
  const a = agentCards(agents.data.usage, agents.data.registry).find((c) => c.id === id && c.id !== 'router');
  if (!a) return <Empty title="No such agent">The registry has five agents.</Empty>;
  const recent = (executions.data?.rows ?? []).filter((r) => r.agents.includes(id)).slice(0, 15);

  return (
    <div className="space-y-4">
      <Stats
        items={[
          { label: 'Runs', value: a.runs },
          { label: 'Outcome', value: <span className="text-sm font-medium">{a.outcome}</span> },
          { label: 'Average time', value: a.averageTime },
          { label: 'Input tokens', value: a.usesModel ? a.input : '—' },
          { label: 'Output tokens', value: a.usesModel ? a.output : '—' },
          { label: 'Total tokens', value: a.usesModel ? a.total : '—', note: a.usesModel ? undefined : 'Uses no model' },
        ]}
      />
      {a.note ? <p className="text-warn">{a.note}</p> : null}
      <Panel title="Configuration">
        <dl className="divide-y divide-line px-4 py-1">
          <Field label="Purpose">{a.purpose}</Field>
          <Field label="Behaviour">{a.description ?? '—'}</Field>
          <Field label="Model / provider">{a.model ?? '—'}</Field>
          <Field label="Availability">{a.enabled ? 'Enabled' : (a.disabledReason ?? 'Disabled')}</Field>
        </dl>
      </Panel>
      <Panel title="Recent executions">
        {recent.length ? (
          <table className="data">
            <thead>
              <tr>
                <th>Execution</th>
                <th>Status</th>
                <th>Started</th>
                <th className="num">Run duration</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((r) => (
                <tr key={r.id}>
                  <td>
                    {r.hasTrace ? (
                      <Link href={`/executions/${r.id}`} className="text-accent">
                        {r.query ?? shortId(r.id)}
                      </Link>
                    ) : (
                      <span className="text-muted">{shortId(r.id)} · trace not retained</span>
                    )}
                  </td>
                  <td>
                    <Status value={r.status} />
                  </td>
                  <td>{formatDateTime(r.startedAt)}</td>
                  <td className="num">{formatDuration(r.durationMs)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <Empty title="This agent has not run yet" />
        )}
      </Panel>
      <p className="text-xs text-muted">This agent's logs, inputs and outputs are in each execution's trace.</p>
    </div>
  );
}
