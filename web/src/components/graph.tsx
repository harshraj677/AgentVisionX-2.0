'use client';
/** The workflow graph. Nodes, edges and statuses are exactly the server snapshot's; this file only places them. */
import { Background, Controls, Handle, MiniMap, Position, ReactFlow, ReactFlowProvider, useReactFlow, type Edge, type Node, type NodeProps } from '@xyflow/react';
import { useEffect, useMemo, useRef, useState } from 'react';

import { layersOf } from '@/services/executionState';
import type { ExecutionNode, ExecutionSnapshot } from '@/types/execution';

import { formatDuration } from '~/lib/format';

import { Status } from './ui';

const WIDTH = 164;
const GAP_X = 36;
const READABLE_ZOOM = 0.75;
const GAP_Y = 96;

type StepData = { node: ExecutionNode };
type StepNode = Node<StepData, 'step'>;

const BORDER: Partial<Record<ExecutionNode['status'], string>> = {
  running: 'border-accent ring-2 ring-accent/30 animate-pulse',
  queued: 'border-accent/50',
  completed: 'border-ok/60',
  failed: 'border-bad',
  skipped: 'border-line border-dashed opacity-60',
  cancelled: 'border-line opacity-70',
};

/** Left to right by dependency depth; steps at the same depth (which may run in parallel) share a column. */
export function layout(snapshot: Pick<ExecutionSnapshot, 'nodes' | 'edges'>, selected: string | null): { nodes: StepNode[]; edges: Edge[] } {
  const nodes = layersOf(snapshot).flatMap((layer, column) =>
    layer.map((node, row): StepNode => ({
      id: node.id,
      type: 'step',
      position: { x: column * (WIDTH + GAP_X), y: (row - (layer.length - 1) / 2) * GAP_Y },
      data: { node },
      selected: node.id === selected,
      width: WIDTH,
      height: 68,
    })),
  );
  const edges = snapshot.edges.map((e): Edge => ({
    id: e.id,
    source: e.source,
    target: e.target,
    animated: e.status === 'active',
    style: {
      stroke: e.status === 'active' ? 'var(--accent)' : 'var(--muted)',
      strokeDasharray: e.status === 'skipped' ? '4 4' : undefined,
      opacity: e.status === 'pending' || e.status === 'skipped' ? 0.45 : 0.9,
    },
  }));
  return { nodes, edges };
}

function Step({ data, selected }: NodeProps<StepNode>) {
  const { node } = data;
  return (
    <button
      type="button"
      aria-label={`${node.name}: ${node.status}`}
      aria-pressed={selected}
      className={`block h-[68px] cursor-pointer text-left rounded-md border bg-panel px-3 py-2 ${BORDER[node.status] ?? 'border-line'} ${selected ? 'outline-2 outline-accent' : ''}`}
      style={{ width: WIDTH }}>
      <Handle type="target" position={Position.Left} isConnectable={false} className="!size-1.5 !border-0 !bg-muted" />
      <span className="block truncate text-sm font-semibold" title={node.name}>
        {node.name}
      </span>
      <span className="mt-1 flex justify-between gap-2 text-xs text-muted">
        <Status value={node.status} />
        <span className="tabular-nums">
          {node.attempts > 1 ? <span className="text-warn">retry {node.attempts - 1} · </span> : null}
          {node.duration_ms != null ? formatDuration(node.duration_ms) : ''}
        </span>
      </span>
      <Handle type="source" position={Position.Right} isConnectable={false} className="!size-1.5 !border-0 !bg-muted" />
    </button>
  );
}

const TYPES = { step: Step };

function Canvas({ snapshot, selected, onSelect }: Props) {
  const { nodes, edges } = useMemo(() => layout(snapshot, selected), [snapshot, selected]);
  const flow = useReactFlow();
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!box.current || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);
  const running = snapshot.nodes.find((n) => n.status === 'running')?.id;
  // Show everything if it stays readable; otherwise keep the text legible and centre on the step in focus. Runs when
  // the graph, the panel size or the running step changes, so manual pan and zoom are not fought on every event.
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const span = Math.max(...nodes.map((n) => n.position.x)) + WIDTH;
      const focus = nodes.find((n) => n.id === running) ?? nodes[0];
      if (!width || span * READABLE_ZOOM <= width * 0.94) void flow.fitView({ padding: 0.06, maxZoom: 1.1 });
      else {
        const left = width / 2 / READABLE_ZOOM - 24; // do not scroll past the first step
        void flow.setCenter(Math.max(left, focus.position.x + WIDTH / 2), 34, { zoom: READABLE_ZOOM });
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [flow, nodes.length, snapshot.execution_id, width, running]);
  return (
    <div ref={box} className="h-full">
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={TYPES}
      onNodeClick={(_, n) => onSelect(n.id)}
      nodesDraggable={false}
      nodesFocusable={false} // each node holds a real button, so Tab and Enter work
      nodesConnectable={false}
      minZoom={0.2}>
      <Background gap={20} color="var(--line)" />
      <Controls showInteractive={false} />
      <MiniMap pannable zoomable className="!hidden md:!block" style={{ width: 150, height: 90 }} />
    </ReactFlow>
    </div>
  );
}

interface Props {
  snapshot: ExecutionSnapshot;
  selected: string | null;
  onSelect: (nodeId: string) => void;
}

export function WorkflowGraph(props: Props) {
  return (
    <div className="flex h-full min-h-[320px] flex-col">
      <div className="min-h-0 flex-1">
        <ReactFlowProvider>
          <Canvas {...props} />
        </ReactFlowProvider>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line px-4 py-2 text-xs text-muted" aria-label="Status legend">
        {['pending', 'queued', 'running', 'completed', 'failed', 'skipped', 'cancelled'].map((s) => (
          <Status key={s} value={s} />
        ))}
      </div>
    </div>
  );
}
