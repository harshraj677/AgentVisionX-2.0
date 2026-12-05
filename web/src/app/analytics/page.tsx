'use client';
import { useState } from 'react';

import { bucketLabel } from '@/services/usageView';
import type { UsageBucketSize } from '@/types/usage';

import { Bars } from '~/components/charts';
import { ErrorNote, Panel, Skeleton, Stats, Tabs } from '~/components/ui';
import { averageDuration, outcomesByDay } from '~/lib/executions';
import { formatCount, formatDuration } from '~/lib/format';
import { useAgentsData, useExecutions, useHistory, useSummary } from '~/lib/queries';

const PERIODS: { key: UsageBucketSize; label: string }[] = [
  { key: 'day', label: 'Daily' },
  { key: 'week', label: 'Weekly' },
  { key: 'month', label: 'Monthly' },
];

export default function Analytics() {
  const [bucket, setBucket] = useState<UsageBucketSize>('day');
  const summary = useSummary();
  const agents = useAgentsData();
  const executions = useExecutions();
  const history = useHistory(bucket);
  const failed = [summary, agents, executions].find((q) => q.error && !q.data);
  if (failed) return <ErrorNote error={failed.error} onRetry={() => void failed.refetch()} />;
  if (!summary.data || !agents.data || !executions.data) return <Skeleton rows={8} />;

  const counts = summary.data.executions;
  const finished = counts.completed + counts.failed;
  const ran = agents.data.usage.filter((a) => a.agent_id !== 'router' && a.runs > 0);

  return (
    <div className="space-y-4">
      <Stats
        items={[
          { label: 'Executions', value: formatCount(counts.total) },
          { label: 'Successful', value: formatCount(counts.completed) },
          { label: 'Failed', value: formatCount(counts.failed) },
          { label: 'Cancelled', value: formatCount(counts.cancelled) },
          { label: 'Success rate', value: finished ? `${Math.round((counts.completed / finished) * 100)}%` : '—', note: 'of completed + failed' },
          { label: 'Average duration', value: formatDuration(averageDuration(executions.data.rows).ms), note: 'recent runs' },
        ]}
      />
      <Panel title="Execution count" action={<Tabs value={bucket} options={PERIODS} onChange={setBucket} />}>
        {history.error ? (
          <ErrorNote error={history.error} />
        ) : history.data ? (
          <Bars
            data={history.data.buckets.map((b) => ({ period: bucketLabel(b.start, bucket), executions: b.executions }))}
            x="period"
            series={[{ key: 'executions', label: 'Executions', color: 'var(--accent)' }]}
            empty="No activity recorded yet."
          />
        ) : (
          <Skeleton />
        )}
      </Panel>
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Agent outcomes">
          <Bars
            data={ran.map((a) => ({ agent: a.name.replace(' Agent', ''), completed: a.succeeded, failed: a.failed, cancelled: a.cancelled }))}
            x="agent"
            stacked
            series={[
              { key: 'completed', label: 'Successful', color: 'var(--ok)' },
              { key: 'failed', label: 'Failed', color: 'var(--bad)' },
              { key: 'cancelled', label: 'Cancelled', color: 'var(--muted)' },
            ]}
            empty="No agent has run yet."
          />
        </Panel>
        <Panel title="Average time per agent">
          <Bars
            data={ran.filter((a) => a.average_duration_ms != null).map((a) => ({ agent: a.name.replace(' Agent', ''), seconds: Math.round(a.average_duration_ms! / 100) / 10 }))}
            x="agent"
            series={[{ key: 'seconds', label: 'Seconds', color: 'var(--accent)' }]}
            empty="No timing recorded yet."
          />
        </Panel>
      </div>
      <Panel title="Outcomes per day (latest 100 executions)">
        <Bars
          data={outcomesByDay(executions.data.rows)}
          x="day"
          stacked
          series={[
            { key: 'completed', label: 'Successful', color: 'var(--ok)' },
            { key: 'failed', label: 'Failed', color: 'var(--bad)' },
            { key: 'cancelled', label: 'Cancelled', color: 'var(--muted)' },
          ]}
          empty="No finished executions yet."
        />
      </Panel>
    </div>
  );
}
