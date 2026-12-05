'use client';
import Link from 'next/link';
import { useState } from 'react';

import { Trace } from '~/components/trace';
import { Empty, ErrorNote, Panel, Skeleton } from '~/components/ui';
import { formatDateTime, shortId } from '~/lib/format';
import { useExecutions } from '~/lib/queries';

export default function Workflow() {
  const q = useExecutions();
  const [picked, setPicked] = useState<string | null>(null);
  if (q.error && !q.data) return <ErrorNote error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <Skeleton rows={6} />;
  const traces = q.data.rows.filter((r) => r.hasTrace);
  if (!traces.length) {
    return (
      <Panel>
        <Empty title="No execution to show">
          <Link href="/chat" className="text-accent">
            Ask a question in Chat
          </Link>
          , then watch it run here.
        </Empty>
      </Panel>
    );
  }
  // Follow the newest run until the user chooses one.
  const id = picked && traces.some((t) => t.id === picked) ? picked : traces[0].id;
  return (
    <div className="space-y-4">
      <label className="flex flex-wrap items-center gap-2">
        <span className="text-muted">Execution</span>
        <select value={picked ?? ''} onChange={(e) => setPicked(e.target.value || null)} className="max-w-full rounded-md border border-line bg-panel px-2 py-1.5">
          <option value="">Latest (follows new runs)</option>
          {traces.map((t) => (
            <option key={t.id} value={t.id}>
              {formatDateTime(t.startedAt)} · {(t.query ?? shortId(t.id)).slice(0, 60)}
            </option>
          ))}
        </select>
      </label>
      <Trace key={id} executionId={id} />
    </div>
  );
}
