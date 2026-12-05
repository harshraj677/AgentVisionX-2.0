/** Follows ONE execution until it finishes. The WebSocket gives live updates; the HTTP snapshot is the authority and
 *  the fallback, so a dropped, blocked or half-open socket never leaves the graph stuck. Timers here only decide WHEN
 *  to ask the server again; they never change a node's status. */
import { ApiError } from '@/services/api';
import { applyEvent, isFinished, mergeSnapshot, parseStreamMessage } from '@/services/executionState';
import type { ExecutionSnapshot } from '@/types/execution';

export type Connection = 'connecting' | 'live' | 'polling' | 'offline' | 'closed';

export interface FollowState {
  snapshot: ExecutionSnapshot | null;
  connection: Connection;
  /** Set when following stopped without a final result. */
  error: { code: string; message: string } | null;
}

export interface SocketLike {
  onmessage: ((event: { data?: unknown }) => void) | null;
  onclose: ((event: { code?: number }) => void) | null;
  onerror: ((event: unknown) => void) | null;
  close: () => void;
}

export interface FollowerDeps {
  fetchSnapshot: (id: string) => Promise<ExecutionSnapshot>;
  openSocket: (id: string) => SocketLike;
}

export const TIMING = {
  pollMs: 1500, // while the socket is not delivering
  safetyPollMs: 10_000, // while it is
  silentSocketMs: 40_000, // the server sends a heartbeat every 15 s
  offlineAfterMs: 8000, // no successful contact for this long = tell the user
  maxWaitMs: 180_000, // the server's own limit is EXECUTION_TIMEOUT_SECONDS (150)
  agentsMaxWaitMs: 330_000, // multi-agent: ORCHESTRATION_TIMEOUT_SECONDS (300)
  reconnectMs: [1000, 2000, 4000, 8000, 10_000],
};

const FATAL_CODES = new Set(['execution_not_found', 'auth_required', 'auth_invalid', 'auth_expired']);
const NO_RECONNECT_CLOSE_CODES = new Set([4400, 4401, 4404]);

export interface Follower {
  /** Resolves with the final snapshot (completed OR failed). Rejects with ApiError if following had to stop. */
  done: Promise<ExecutionSnapshot>;
  stop: () => void;
}

export function followExecution(
  id: string,
  deps: FollowerDeps,
  onChange: (state: FollowState) => void,
  initial: ExecutionSnapshot | null = null,
): Follower {
  let state: FollowState = { snapshot: initial, connection: 'connecting', error: null };
  let socket: SocketLike | null = null;
  let pollTimer: ReturnType<typeof setTimeout> | undefined;
  let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
  let attempts = 0;
  let polling = false;
  let pollAgain = false;
  let ended = false;
  let lastContact = Date.now();
  let lastSocketMessage = Date.now();
  let resolve!: (s: ExecutionSnapshot) => void;
  let reject!: (e: ApiError) => void;
  const done = new Promise<ExecutionSnapshot>((res, rej) => {
    resolve = res;
    reject = rej;
  });

  const emit = (patch: Partial<FollowState>) => {
    state = { ...state, ...patch };
    onChange(state);
  };

  const dropSocket = () => {
    const s = socket;
    socket = null;
    if (!s) return;
    s.onmessage = s.onclose = s.onerror = null;
    try {
      s.close();
    } catch {
      // Already closed.
    }
  };

  const end = (error: ApiError | null) => {
    if (ended) return;
    ended = true;
    clearTimeout(pollTimer);
    clearTimeout(reconnectTimer);
    clearTimeout(deadline);
    dropSocket();
    emit({ connection: 'closed', error: error ? { code: error.code, message: error.message } : null });
    if (error) reject(error);
    else resolve(state.snapshot as ExecutionSnapshot);
  };

  const accept = (snapshot: ExecutionSnapshot) => {
    if (snapshot !== state.snapshot) emit({ snapshot });
    if (isFinished(snapshot)) end(null);
  };

  const schedulePoll = () => {
    clearTimeout(pollTimer);
    if (!ended) pollTimer = setTimeout(() => void poll(), state.connection === 'live' ? TIMING.safetyPollMs : TIMING.pollMs);
  };

  const poll = async () => {
    if (ended) return;
    if (polling) {
      pollAgain = true;
      return;
    }
    polling = true;
    clearTimeout(pollTimer);
    if (state.connection === 'live' && Date.now() - lastSocketMessage > TIMING.silentSocketMs) socketLost();
    try {
      const snapshot = await deps.fetchSnapshot(id);
      if (!ended) {
        lastContact = Date.now();
        if (state.connection === 'offline' || state.connection === 'connecting') emit({ connection: 'polling' });
        accept(mergeSnapshot(state.snapshot, snapshot));
      }
    } catch (e) {
      if (!ended) {
        if (e instanceof ApiError && FATAL_CODES.has(e.code)) end(e);
        else if (state.connection !== 'live' && Date.now() - lastContact >= TIMING.offlineAfterMs) emit({ connection: 'offline' });
      }
    } finally {
      polling = false;
    }
    if (pollAgain) {
      pollAgain = false;
      void poll();
    } else {
      schedulePoll();
    }
  };

  const socketLost = (code?: number) => {
    dropSocket();
    if (ended) return;
    if (state.connection === 'live') {
      emit({ connection: 'polling' });
      schedulePoll(); // switch to the fast interval. Not done otherwise: repeated failures must not keep delaying the poll
    }
    if (code !== undefined && NO_RECONNECT_CLOSE_CODES.has(code)) return; // polling will report why
    clearTimeout(reconnectTimer);
    const wait = TIMING.reconnectMs[Math.min(attempts, TIMING.reconnectMs.length - 1)];
    attempts += 1;
    reconnectTimer = setTimeout(connect, wait);
  };

  const connect = () => {
    if (ended) return;
    dropSocket();
    let s: SocketLike;
    try {
      s = deps.openSocket(id);
    } catch {
      return socketLost();
    }
    socket = s;
    lastSocketMessage = Date.now();
    s.onerror = () => {}; // a close event always follows
    s.onclose = (event) => {
      socketLost(event?.code);
      void poll(); // a close often means "finished": ask right away
    };
    s.onmessage = (event) => {
      if (ended) return;
      const message = parseStreamMessage(event.data);
      if (!message) return; // malformed or unknown: ignored, the safety poll keeps the state correct
      lastSocketMessage = lastContact = Date.now();
      if (message.type === 'snapshot') {
        if (message.snapshot.execution_id !== id) return;
        attempts = 0;
        emit({ connection: 'live' });
        accept(mergeSnapshot(state.snapshot, message.snapshot));
        schedulePoll();
      } else if (message.type === 'event') {
        if (!state.snapshot) return void poll();
        const result = applyEvent(state.snapshot, message.event);
        if (result.outcome === 'applied') accept(result.snapshot);
        else if (result.outcome === 'gap') void poll();
      } else if (message.type === 'error') {
        void poll(); // HTTP says whether this is fatal
      }
    };
  };

  const deadline = setTimeout(
    () => end(new ApiError('The server has not finished this request yet. Open the graph again to check on it.', 'timeout')),
    initial?.workflow === 'agents' ? TIMING.agentsMaxWaitMs : TIMING.maxWaitMs,
  );

  if (initial && isFinished(initial)) {
    queueMicrotask(() => end(null));
  } else {
    connect();
    schedulePoll();
    if (!initial) void poll(); // recovery: show the current state without waiting for the socket
  }

  return { done, stop: () => end(new ApiError('Stopped waiting for the server.', 'cancelled')) };
}
