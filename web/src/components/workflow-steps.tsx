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
    <div className="overflow-x-auto px-6 py-2 lg:px-8" aria-label="Workflow steps">
      <ol className="flex w-full items-center gap-1" style={{ minWidth: `${columns.length * 8.25}rem` }}>
        {columns.map((layer, i) => (
          <li key={layer.map((n) => n.id).join('|')} className="flex min-w-0 flex-1 items-center gap-1">
            <ul className="flex min-w-0 flex-1 flex-col gap-1.5">
              {layer.map((node) => (
                <Step key={node.id} node={node} active={node.id === selected} onSelect={onSelect} />
              ))}
            </ul>
            {i < columns.length - 1 ? <ChevronRight aria-hidden className="size-4 shrink-0 text-muted/60" /> : null}
          </li>
        ))}
      </ol>
    </div>
  );
}

function Step({ node, active, onSelect }: { node: ExecutionNode; active: boolean; onSelect: (id: string) => void }) {
  const tone =
    node.status === 'failed' && !active
      ? 'border-bad/50'
      : node.status === 'running' && !active
        ? 'border-running/50 bg-running/5'
        : 'border-line';
  return (
    <li>
      <button
        type="button"
        aria-label={`${node.name}: ${node.status}`}
        aria-pressed={active}
        onClick={() => onSelect(node.id)}
        className={`flex w-full min-w-32 items-center gap-2 rounded-md border px-2.5 py-2 text-left transition-colors ${
          active ? 'border-accent bg-accent text-white' : `${tone} bg-panel hover:bg-subtle`
        } ${node.status === 'skipped' || node.status === 'cancelled' ? 'opacity-70' : ''}`}>
        <span className={active ? 'rounded-full bg-white' : ''}>
          <StatusIcon status={node.status} />
        </span>
        <span className="min-w-0">
          <span className="block truncate text-sm font-medium" title={node.name}>
            {node.name}
          </span>
          <span className={`block truncate text-xs tabular-nums ${active ? 'text-white/80' : 'text-muted'}`}>
            {node.duration_ms != null ? formatDuration(node.duration_ms) : node.status === 'running' ? 'Running' : node.status === 'pending' ? 'Pending' : node.status === 'queued' ? 'Queued' : node.status === 'skipped' ? 'Skipped' : node.status === 'cancelled' ? 'Cancelled' : ''}
            {node.attempts > 1 ? ` · retry ${node.attempts - 1}` : ''}
          </span>
        </span>
      </button>
    </li>
  );
}
