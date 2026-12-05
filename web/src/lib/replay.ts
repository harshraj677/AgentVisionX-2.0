/** Rebuilds a finished run from its recorded events, using the same reducer as live updates. Pure: it reads recorded
 *  data only and never starts, repeats or estimates anything. */
import { applyEvent } from '@/services/executionState';
import type { ExecutionEvent, ExecutionNode, ExecutionSnapshot } from '@/types/execution';

const blank = (n: ExecutionNode): ExecutionNode => ({
  ...n, status: 'pending', input: null, output: null, started_at: null, completed_at: null, duration_ms: null, error: null,
  usage: null, attempts: 0,
});

/** The graph before anything happened. Agent steps do not exist until the recorded plan adds them. */
export function initialState(final: ExecutionSnapshot, events: ExecutionEvent[]): ExecutionSnapshot {
  const planned = events.find((e) => e.event_type === 'orchestration.plan_created')?.data.nodes;
  const nodes = (planned ?? final.nodes).filter((n) => !n.agent_id).map((n) => ({ ...blank(n), depends_on: [] }));
  return {
    ...final, status: 'pending', query: null, started_at: null, completed_at: null, duration_ms: null, error: null,
    usage: null, result: null, orchestration: null, current_node_id: null, logs: [], last_seq: 0, nodes,
    edges: nodes.slice(1).map((n, i) => ({ id: `${nodes[i].id}->${n.id}`, source: nodes[i].id, target: n.id, status: 'pending' })),
  };
}

export interface Replay {
  /** frames[i] is the state after the first i events; frames[0] is before the run. */
  frames: ExecutionSnapshot[];
  events: ExecutionEvent[];
  /** False when events are missing or do not fit; the frames stop at the last one that did. */
  complete: boolean;
}

export function buildReplay(final: ExecutionSnapshot, events: ExecutionEvent[]): Replay {
  const frames = [initialState(final, events)];
  for (const event of events) {
    const applied = applyEvent(frames[frames.length - 1], event);
    if (applied.outcome !== 'applied') return { frames, events: events.slice(0, frames.length - 1), complete: false };
    frames.push(applied.snapshot);
  }
  return { frames, events, complete: (events.at(-1)?.seq ?? 0) === final.last_seq };
}

/** Position just after the event that started this step (0 if it never started). */
export function positionOfStep(replay: Replay, nodeId: string): number {
  const at = replay.events.findIndex((e) => e.node_id === nodeId && /\.(started|skipped|cancelled)$/.test(e.event_type));
  return at + 1;
}

export const MAX_GAP_MS = 3000;

/** Wait before showing the next event: the recorded gap divided by the speed, with long waits shortened. */
export function delayBefore(replay: Replay, position: number, speed: number): number {
  const next = replay.events[position];
  const previous = replay.events[position - 1];
  const gap = next && previous ? Date.parse(next.timestamp) - Date.parse(previous.timestamp) : 0;
  return Math.max(60, Math.min(MAX_GAP_MS, Number.isFinite(gap) ? gap : 0) / speed);
}

export const offsetMs = (replay: Replay, position: number): number | null => {
  const first = replay.events[0];
  const at = replay.events[position - 1];
  return first && at ? Date.parse(at.timestamp) - Date.parse(first.timestamp) : null;
};

export interface RunTotals {
  retries: number;
  revisions: number;
}

export function totalsOf(s: ExecutionSnapshot): RunTotals {
  return {
    retries: s.nodes.reduce((sum, n) => sum + Math.max(0, n.attempts - 1), 0),
    revisions: s.nodes.filter((n) => n.agent_id === 'writing' && /_rev\d+$/.test(n.id)).length,
  };
}
