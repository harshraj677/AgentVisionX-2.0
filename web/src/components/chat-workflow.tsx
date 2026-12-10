'use client';
/** The execution summary and workflow step row at the top of Chat. Data is the live execution snapshot plus the server's
 *  metrics for it; nothing is added. A clicked step is selected in the intelligence panel below the conversation. */
import type { RunRecord } from '@/services/runRecord';

import type { FollowState } from '@/services/executionFollower';

import { finished, useMetrics } from '~/lib/intelligence';
import { money } from '~/lib/lab';

import { ExecutionSummary } from './execution-panel';
import { Skeleton, Status } from './ui';
import { WorkflowSteps } from './workflow-steps';

interface StripProps {
  live: FollowState;
  saved?: RunRecord;
  selected: string | null;
  /** Called with the clicked step, or null when the selected step is clicked again. */
  onSelect: (nodeId: string | null) => void;
}

export function ChatWorkflow({ live, saved, selected, onSelect }: StripProps) {
  const { snapshot, connection, error } = live;
  const metrics = useMetrics(snapshot).data;
  if (!snapshot) {
    if (error?.code === 'execution_not_found') {
      return (
        <div className="shrink-0 border-b border-line px-6 py-2 lg:px-8">
          <p className="font-medium">The full workflow is no longer available.</p>
          <p className="text-muted">The server keeps executions in memory for a limited time. The reply and its saved summary are below.</p>
          {saved?.steps.length ? (
            <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
              {saved.steps.map((s) => (
                <li key={s.nodeId} className="flex items-center gap-2">
                  {s.name} <Status value={s.status} />
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      );
    }
    return error ? (
      <p role="alert" className="shrink-0 border-b border-line px-4 py-2 text-bad">
        {error.message}
      </p>
    ) : (
      <div className="shrink-0 border-b border-line">
        <Skeleton rows={2} />
      </div>
    );
  }
  const cost = {
    estimated: money(metrics?.totals.estimated_cost, metrics?.currency),
    actual: money(finished(snapshot) ? metrics?.actual_cost : null, metrics?.currency),
    note: 'Provider-reported tokens x the prices you entered in Usage. Not a provider invoice. Actual is shown only when every call has usage and a price.',
  };
  return (
    <section aria-label="Workflow execution" className="shrink-0 border-b border-line bg-panel">
      <ExecutionSummary snapshot={snapshot} linkToTrace connection={connection} cancellable cost={cost} />
      <WorkflowSteps snapshot={snapshot} selected={selected} onSelect={(id) => onSelect(id === selected ? null : id)} />
    </section>
  );
}
