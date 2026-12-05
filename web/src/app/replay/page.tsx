'use client';
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import { useState } from 'react';

import { Button, Empty, ErrorNote, Panel, Skeleton, Status } from '~/components/ui';
import { api } from '~/lib/api';
import { formatDateTime, formatDuration, titleCase } from '~/lib/format';

const PAGE = 20;

export default function ReplayPicker() {
  const [offset, setOffset] = useState(0);
  const q = useQuery({
    queryKey: ['replay-list', offset],
    queryFn: () => api.executions({ limit: PAGE, offset }),
    refetchInterval: 10_000,
  });
  if (q.error && !q.data) return <ErrorNote error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <Skeleton rows={8} />;
  const { executions, total, persisted } = q.data;
  return (
    <div className="space-y-3">
      <p className="text-muted">
        Choose a finished run to step through its recorded events. Replaying calls no model and no search.
        {persisted ? '' : ' History is switched off or unavailable, so only runs still in server memory are listed.'}
      </p>
      <Panel>
        {executions.length ? (
          <div className="overflow-x-auto">
            <table className="data">
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Agents</th>
                  <th>Status</th>
                  <th>Started</th>
                  <th className="num">Duration</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {executions.map((e) => (
                  <tr key={e.execution_id}>
                    <td className="max-w-md truncate" title={e.query ?? undefined}>{e.query ?? <span className="text-muted">Query not recorded</span>}</td>
                    <td>{e.agents.length ? e.agents.map(titleCase).join(', ') : `${titleCase(e.workflow)} workflow`}</td>
                    <td><Status value={e.status} /></td>
                    <td className="whitespace-nowrap">{formatDateTime(e.created_at)}</td>
                    <td className="num">{formatDuration(e.duration_ms)}</td>
                    <td>
                      {e.status === 'running' || e.status === 'pending' ? (
                        <Link className="text-accent" href={`/executions/${e.execution_id}`}>Watch</Link>
                      ) : (
                        <Link className="text-accent" href={`/replay/${e.execution_id}`}>Replay</Link>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty title="No recorded runs yet">Send a message in Chat to create one.</Empty>
        )}
        {total > PAGE ? (
          <div className="flex items-center justify-end gap-3 px-3 py-2">
            <span className="text-muted">{offset + 1}–{offset + executions.length} of {total}</span>
            <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Newer</Button>
            <Button disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>Older</Button>
          </div>
        ) : null}
      </Panel>
    </div>
  );
}
