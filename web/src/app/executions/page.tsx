'use client';
import Link from 'next/link';
import { useState } from 'react';

import type { ExecutionStatus } from '@/types/execution';

import { Button, Empty, ErrorNote, Panel, Skeleton, Status, Tabs } from '~/components/ui';
import { filterExecutions, type SortKey } from '~/lib/executions';
import { formatCount, formatDateTime, formatDuration, shortId, titleCase } from '~/lib/format';
import { useExecutions } from '~/lib/queries';

type Filter = 'all' | ExecutionStatus;
const FILTERS: { key: Filter; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'running', label: 'Running' },
  { key: 'completed', label: 'Completed' },
  { key: 'failed', label: 'Failed' },
  { key: 'cancelled', label: 'Cancelled' },
];
const PAGE = 20;

export default function Executions() {
  const q = useExecutions();
  const [status, setStatus] = useState<Filter>('all');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState<{ key: SortKey; ascending: boolean }>({ key: 'startedAt', ascending: false });
  const [page, setPage] = useState(0);

  if (q.error && !q.data) return <ErrorNote error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <Skeleton rows={8} />;

  const rows = filterExecutions(q.data.rows, status, search, sort.key, sort.ascending);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const current = Math.min(page, pages - 1);
  const header = (label: string, key: SortKey, className = '') => (
    <th className={className} aria-sort={sort.key === key ? (sort.ascending ? 'ascending' : 'descending') : undefined}>
      <button type="button" className="font-semibold" onClick={() => setSort({ key, ascending: sort.key === key ? !sort.ascending : false })}>
        {label}
        {sort.key === key ? (sort.ascending ? ' ↑' : ' ↓') : ''}
      </button>
    </th>
  );

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs value={status} options={FILTERS} onChange={(v) => (setStatus(v), setPage(0))} />
        <input
          type="search"
          aria-label="Search executions"
          placeholder="Search query, ID, agent or error"
          value={search}
          onChange={(e) => (setSearch(e.target.value), setPage(0))}
          className="w-full max-w-xs rounded-md border border-line bg-panel px-3 py-1.5"
        />
      </div>
      <Panel>
        {rows.length ? (
          <div className="overflow-x-auto">
            <table className="data">
              <thead>
                <tr>
                  <th>Execution</th>
                  <th>Query</th>
                  <th>Agents</th>
                  <th>Status</th>
                  {header('Started', 'startedAt')}
                  {header('Duration', 'durationMs', 'num')}
                  {header('Tokens', 'tokens', 'num')}
                </tr>
              </thead>
              <tbody>
                {rows.slice(current * PAGE, (current + 1) * PAGE).map((r) => (
                  <tr key={r.id}>
                    <td className="font-mono text-xs">
                      {r.hasTrace ? (
                        <Link href={`/executions/${r.id}`} className="text-accent">
                          {shortId(r.id)}
                        </Link>
                      ) : (
                        <span title="The trace is no longer held by the server">{shortId(r.id)}</span>
                      )}
                    </td>
                    <td className="max-w-xs truncate" title={r.query ?? undefined}>
                      {r.query ?? <span className="text-muted">{r.hasTrace ? 'Not shown' : 'Not retained'}</span>}
                    </td>
                    <td className="min-w-40 max-w-56">
                      {r.agents.length ? r.agents.map(titleCase).join(', ') : <span className="text-muted">{titleCase(r.workflow)} workflow</span>}
                    </td>
                    <td>
                      <Status value={r.status} />
                      {r.error ? (
                        <p className="max-w-48 truncate text-xs text-bad" title={r.error}>
                          {r.error}
                        </p>
                      ) : null}
                    </td>
                    <td className="whitespace-nowrap">{formatDateTime(r.startedAt)}</td>
                    <td className="num">{formatDuration(r.durationMs)}</td>
                    <td className="num">{r.tokens == null ? 'Unavailable' : formatCount(r.tokens)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty title={q.data.rows.length ? 'No executions match' : 'No executions yet'}>
            {q.data.rows.length ? 'Change the filter or search.' : 'Send a message in Chat to create one.'}
          </Empty>
        )}
        {pages > 1 ? (
          <div className="flex items-center justify-end gap-3 px-3 py-2">
            <span className="text-muted">
              Page {current + 1} of {pages}
            </span>
            <Button disabled={current === 0} onClick={() => setPage(current - 1)}>
              Previous
            </Button>
            <Button disabled={current >= pages - 1} onClick={() => setPage(current + 1)}>
              Next
            </Button>
          </div>
        ) : null}
      </Panel>
      <p className="text-xs text-muted">
        {q.data.persisted
          ? `Queries and traces are stored on the server${q.data.retentionDays ? ` for ${q.data.retentionDays} days` : ''} (latest 200 of ${q.data.total} shown). `
          : `Queries and traces are held in server memory for up to ${Math.round(q.data.ttlSeconds / 60)} minutes and are lost on restart. `}
        Rows without a trace come from the usage record (latest 100), which keeps no text; their tokens count only calls that reported usage.
      </p>
    </div>
  );
}
