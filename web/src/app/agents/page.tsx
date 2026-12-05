'use client';
import Link from 'next/link';

import { agentCards } from '@/services/usageView';

import { ErrorNote, Panel, Skeleton } from '~/components/ui';
import { useAgentsData } from '~/lib/queries';

export default function Agents() {
  const q = useAgentsData();
  if (q.error && !q.data) return <ErrorNote error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <Skeleton rows={6} />;
  const cards = agentCards(q.data.usage, q.data.registry).filter((a) => a.id !== 'router');
  return (
    <div className="space-y-3">
      <Panel>
        <div className="overflow-x-auto">
          <table className="data">
            <thead>
              <tr>
                <th>Agent</th>
                <th>Availability</th>
                <th>Model / provider</th>
                <th className="num">Runs</th>
                <th>Outcome</th>
                <th className="num">Average time</th>
                <th className="num">Total tokens</th>
              </tr>
            </thead>
            <tbody>
              {cards.map((a) => (
                <tr key={a.id}>
                  <td className="min-w-64">
                    <Link href={`/agents/${a.id}`} className="font-medium text-accent">
                      {a.name}
                    </Link>
                    <p className="text-muted">{a.purpose}</p>
                  </td>
                  <td>
                    <span className={a.enabled ? 'text-ok' : 'text-bad'}>{a.enabled ? 'Enabled' : 'Disabled'}</span>
                    {a.disabledReason ? <p className="text-bad">{a.disabledReason}</p> : null}
                  </td>
                  <td>{a.model ?? '—'}</td>
                  <td className="num">{a.runs}</td>
                  <td>{a.outcome}</td>
                  <td className="num">{a.averageTime}</td>
                  <td className="num">{a.usesModel ? a.total : 'No model'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <p className="text-xs text-muted">The registry is fixed. Availability follows the server's configuration.</p>
    </div>
  );
}
