'use client';
/** The workflow as a horizontal sequence of steps. Columns are the server's dependency layers, so steps that can run
 *  in parallel stack in one column. Only the snapshot's nodes, edges and statuses are drawn. */
import { Ban, ChevronRight, CircleCheck, CircleDashed, CircleX, LoaderCircle, Minus } from 'lucide-react';
import type { ReactNode } from 'react';

import { layersOf } from '@/services/executionState';
import type { ExecutionNode, ExecutionSnapshot, NodeStatus } from '@/types/execution';

import { formatDuration } from '~/lib/format';

export function StatusIcon({ status, className = '' }: { status: NodeStatus; className?: string }) {
  const c = `size-4 shrink-0 ${className}`;
  const icons: Record<NodeStatus, ReactNode> = {
    completed: <CircleCheck aria-hidden className={`${c} text-ok`} />,
    failed: <CircleX aria-hidden className={`${c} text-bad`} />,
    running: <LoaderCircle aria-hidden className={`${c} animate-spin text-running`} />,
    queued: <CircleDashed aria-hidden className={`${c} text-running`} />,
    pending: <CircleDashed aria-hidden className={`${c} text-muted`} />,
    skipped: <Minus aria-hidden className={`${c} text-muted`} />,
    cancelled: <Ban aria-hidden className={`${c} text-muted`} />,
  };
  return <>{icons[status] ?? icons.pending}</>;
}

export function WorkflowSteps({ snapshot, selected, onSelect }: { snapshot: ExecutionSnapshot; selected: string | null; onSelect: (id: string) => void }) {
  const columns = layersOf(snapshot);
  return (
    <div className="overflow-x-auto px-3 py-1.5 lg:px-5" aria-label="Workflow steps">
      <ol className="flex w-full items-center gap-1" style={{ minWidth: `${columns.length * 10.25}rem` }}>
        {columns.map((layer, i) => (
          <li key={layer.map((n) => n.id).join('|')} className="flex min-w-0 flex-1 basis-0 items-center gap-0.5">
            <ul className="flex min-w-0 flex-1 flex-col gap-1">
              {layer.map((node) => (
                <Step key={node.id} node={node} active={node.id === selected} onSelect={onSelect} />
              ))}
            </ul>
            {i < columns.length - 1 ? <ChevronRight aria-hidden className="size-3 shrink-0 text-muted/70" /> : null}
          </li>
        ))}
      </ol>
    </div>
  );
}

const WAITING: Partial<Record<NodeStatus, string>> = { running: 'Running', pending: 'Pending', queued: 'Queued', skipped: 'Skipped', cancelled: 'Cancelled', failed: 'Failed' };

function Step({ node, active, onSelect }: { node: ExecutionNode; active: boolean; onSelect: (id: string) => void }) {
  const tone = active
    ? 'border-accent bg-accent-soft ring-1 ring-accent'
    : node.status === 'failed'
      ? 'border-bad/50 bg-bad/5'
      : node.status === 'running'
        ? 'border-running/50 bg-running/5'
        : 'border-line bg-panel hover:bg-subtle';
  const time = node.duration_ms != null ? formatDuration(node.duration_ms) : '';
  return (
    <li>
      <button
        type="button"
        aria-label={`${node.name}: ${node.status}`}
        aria-pressed={active}
        title={`${node.name}: ${node.status}`}
        onClick={() => onSelect(node.id)}
        className={`flex h-11 w-full items-center gap-1.5 rounded-md border px-2 text-left transition-colors ${tone} ${node.status === 'skipped' || node.status === 'cancelled' ? 'opacity-70' : ''}`}>
        <StatusIcon status={node.status} />
        <span className="min-w-0">
          <span className="block truncate text-[11.5px] font-semibold">{node.name}</span>
          <span className="block truncate text-xs tabular-nums text-muted">
            {node.status === 'completed' ? time : `${WAITING[node.status] ?? ''}${time ? ` · ${time}` : ''}`}
            {node.attempts > 1 ? ` · retry ${node.attempts - 1}` : ''}
          </span>
        </span>
      </button>
    </li>
  );
}
