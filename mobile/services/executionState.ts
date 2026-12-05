/** Pure graph-state logic (no React Native imports). The graph only ever changes by applying what the server sent:
 *  a snapshot, or the next event in sequence. Nothing here advances a node on its own. */
import type {
  EdgeStatus,
  ExecutionEdge,
  ExecutionEvent,
  ExecutionLog,
  ExecutionNode,
  ExecutionSnapshot,
  NodeStatus,
  StreamMessage,
} from '@/types/execution';

const NODE_STATUSES: readonly string[] = ['pending', 'running', 'completed', 'failed', 'skipped'];
const EXECUTION_STATUSES: readonly string[] = ['pending', 'running', 'completed', 'failed'];
const EDGE_FOR_TARGET: Record<NodeStatus, EdgeStatus> = {
  pending: 'pending',
  running: 'active',
  completed: 'completed',
  failed: 'completed',
  skipped: 'skipped',
};

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);

const isNode = (v: unknown): boolean =>
  isObject(v) && typeof v.id === 'string' && typeof v.name === 'string' && NODE_STATUSES.includes(v.status as string);

const isLog = (v: unknown): boolean =>
  isObject(v) && typeof v.id === 'number' && typeof v.message === 'string' && typeof v.level === 'string';

/** Throws if `body` is not a usable execution snapshot. */
export function validateExecution(body: unknown): asserts body is ExecutionSnapshot {
  if (
    !isObject(body) ||
    typeof body.execution_id !== 'string' ||
    !EXECUTION_STATUSES.includes(body.status as string) ||
    typeof body.last_seq !== 'number' ||
    !Array.isArray(body.nodes) ||
    !body.nodes.every(isNode) ||
    !Array.isArray(body.edges) ||
    !Array.isArray(body.logs) ||
    !body.logs.every(isLog) ||
    !Array.isArray(body.unavailable_stages)
  ) {
    throw new TypeError('bad execution snapshot');
  }
}

export const isFinished = (s: Pick<ExecutionSnapshot, 'status'> | null | undefined): boolean =>
  s?.status === 'completed' || s?.status === 'failed';

/** Parses one WebSocket frame. Returns null for anything malformed or unknown, which the caller ignores. */
export function parseStreamMessage(raw: unknown): StreamMessage | null {
  if (typeof raw !== 'string') return null;
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!isObject(value)) return null;
  switch (value.type) {
    case 'heartbeat':
    case 'pong':
      return { type: value.type };
    case 'error':
      return typeof value.code === 'string'
        ? { type: 'error', code: value.code, message: String(value.message ?? '') }
        : null;
    case 'snapshot':
      try {
        validateExecution(value.snapshot);
      } catch {
        return null;
      }
      return { type: 'snapshot', snapshot: value.snapshot as ExecutionSnapshot };
    case 'event': {
      const e = value.event;
      if (!isObject(e) || typeof e.seq !== 'number' || typeof e.execution_id !== 'string' || typeof e.event_type !== 'string' || !isObject(e.data)) {
        return null;
      }
      const type = e.event_type;
      if (type === 'node.log') {
        if (!isLog(e.data.log)) return null;
      } else if (type.startsWith('node.')) {
        if (!isNode(e.data.node)) return null;
      } else if (type.startsWith('execution.')) {
        if (!isObject(e.data.execution) || !EXECUTION_STATUSES.includes(e.data.execution.status as string)) return null;
      } else {
        return null;
      }
      return { type: 'event', event: e as unknown as ExecutionEvent };
    }
    default:
      return null;
  }
}

/** A snapshot (from HTTP or the socket) replaces the current state only if it is not older. */
export function mergeSnapshot(current: ExecutionSnapshot | null, incoming: ExecutionSnapshot): ExecutionSnapshot {
  if (!current) return incoming;
  if (incoming.execution_id !== current.execution_id) return current;
  return incoming.last_seq > current.last_seq ? incoming : current;
}

export type Applied =
  | { outcome: 'applied'; snapshot: ExecutionSnapshot }
  /** Already reflected (duplicate or older than the snapshot), or for another execution. */
  | { outcome: 'ignored' }
  /** At least one earlier event never arrived: fetch a fresh snapshot. */
  | { outcome: 'gap' };

const withEdges = (edges: ExecutionEdge[], node: ExecutionNode): ExecutionEdge[] =>
  edges.map((e) => (e.target === node.id ? { ...e, status: EDGE_FOR_TARGET[node.status] } : e));

export function applyEvent(snapshot: ExecutionSnapshot, event: ExecutionEvent): Applied {
  if (event.execution_id !== snapshot.execution_id || event.seq <= snapshot.last_seq) return { outcome: 'ignored' };
  if (event.seq !== snapshot.last_seq + 1) return { outcome: 'gap' };

  let next: ExecutionSnapshot = { ...snapshot, last_seq: event.seq };
  const { node, log, execution } = event.data;
  if (event.event_type === 'node.log') {
    if (log && !next.logs.some((l) => l.id === log.id)) next.logs = [...next.logs, log];
  } else if (event.event_type.startsWith('node.')) {
    if (!node || !next.nodes.some((n) => n.id === node.id)) return { outcome: 'gap' }; // graph mismatch: re-sync
    next.nodes = next.nodes.map((n) => (n.id === node.id ? node : n));
    next.edges = withEdges(next.edges, node);
    next.current_node_id = event.data.current_node_id ?? null;
    next.query = event.data.query ?? next.query;
  } else if (execution) {
    next = { ...next, ...execution, execution_id: next.execution_id, last_seq: event.seq };
  }
  return { outcome: 'applied', snapshot: next };
}

// ---- presentation helpers (pure, so they are testable without a React Native runtime) --------------------------------

export interface NodeAppearance {
  label: string;
  tone: 'neutral' | 'active' | 'success' | 'danger' | 'muted';
  /** Ionicons name; null while running, where the UI shows a spinner. */
  icon: 'ellipse-outline' | 'checkmark-circle' | 'close-circle' | 'remove-circle-outline' | null;
}

const APPEARANCE: Record<NodeStatus, NodeAppearance> = {
  pending: { label: 'Pending', tone: 'neutral', icon: 'ellipse-outline' },
  running: { label: 'Running', tone: 'active', icon: null },
  completed: { label: 'Completed', tone: 'success', icon: 'checkmark-circle' },
  failed: { label: 'Failed', tone: 'danger', icon: 'close-circle' },
  skipped: { label: 'Skipped', tone: 'muted', icon: 'remove-circle-outline' },
};

export const nodeAppearance = (status: NodeStatus): NodeAppearance => APPEARANCE[status] ?? APPEARANCE.pending;

export function progressOf(s: ExecutionSnapshot): { completed: number; total: number } {
  return { completed: s.nodes.filter((n) => n.status === 'completed').length, total: s.nodes.length };
}

/** One line saying where the execution is, from node states only. */
export function summaryOf(s: ExecutionSnapshot): string {
  const { completed, total } = progressOf(s);
  if (s.status === 'completed') return `Completed · ${completed}/${total} steps`;
  if (s.status === 'failed') {
    const failed = s.nodes.find((n) => n.status === 'failed');
    return failed ? `Failed at ${failed.name}` : 'Failed';
  }
  const running = s.nodes.find((n) => n.id === s.current_node_id);
  return running ? `Running: ${running.name} · ${completed}/${total} done` : `Starting · ${completed}/${total} done`;
}

export const logsForNode = (s: ExecutionSnapshot, nodeId: string): ExecutionLog[] => s.logs.filter((l) => l.node_id === nodeId);

export function formatDuration(ms: number | null | undefined): string {
  if (ms == null) return '—';
  if (ms < 1) return '<1 ms';
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(2)} s`;
}

/** Local wall-clock time with milliseconds. */
export function formatTime(iso: string | null | undefined): string {
  const d = iso ? new Date(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return '—';
  const p = (n: number, w = 2) => String(n).padStart(w, '0');
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${p(d.getMilliseconds(), 3)}`;
}

const SECRET_KEY = /(api[_-]?key|authorization|password|secret|credential|access[_-]?token)/i;

/** Text for a node's input/output. The server already sends only value-safe data; this is a second line of defence
 *  that hides any field whose NAME says it holds a credential. */
export function formatPayload(payload: Record<string, unknown> | null): string {
  if (!payload) return '';
  return JSON.stringify(payload, (key, value) => (SECRET_KEY.test(key) ? '[hidden]' : value), 2);
}
