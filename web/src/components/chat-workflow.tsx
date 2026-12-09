'use client';
/** The workflow strip at the top of Chat (summary and step row) and the separate step inspection view that replaces the
 *  conversation when a step is clicked. Data is the live execution snapshot; nothing is added. */
import { ArrowLeft, MessageSquare } from 'lucide-react';

import type { RunRecord } from '@/services/runRecord';
import type { ExecutionNode, ExecutionSnapshot } from '@/types/execution';

import type { FollowState } from '@/services/executionFollower';

import { ExecutionSummary, StepDetails } from './execution-panel';
import { Button, Skeleton, Status } from './ui';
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
  const node = snapshot.nodes.find((n) => n.id === selected) ?? null;
  return (
    <section aria-label="Workflow execution" className="shrink-0 border-b border-line bg-panel">
      <ExecutionSummary snapshot={snapshot} linkToTrace connection={connection} cancellable />
      <WorkflowSteps snapshot={snapshot} selected={node?.id ?? null} onSelect={(id) => onSelect(id === node?.id ? null : id)} />
    </section>
  );
}

/** Replaces the conversation, answer and composer while a step is selected. */
export function StepInspection({
  snapshot,
  node,
  onBack,
  onContinue,
}: {
  snapshot: ExecutionSnapshot;
  node: ExecutionNode;
  onBack: () => void;
  onContinue: () => void;
}) {
  return (
    <div data-testid="step-inspection" className="flex min-h-0 flex-1 flex-col bg-panel">
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-line px-6 py-2 lg:px-8">
        <Button variant="secondary" onClick={onBack}>
          <ArrowLeft className="size-4" /> Back to Chat
        </Button>
        <Button variant="primary" onClick={onContinue}>
          <MessageSquare className="size-4" /> Continue Chat
        </Button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <StepDetails key={node.id} snapshot={snapshot} node={node} />
      </div>
    </div>
  );
}
