/** App-wide cache of followed executions, so the chat screen and the graph screen share ONE connection per execution.
 *  Not persisted: the server snapshot is how state is recovered after the app restarts. */
import { ApiError, executionSocketUrl, getExecution, startExecution, tokenForApi } from '@/services/api';
import { isAuthEnabled, onSignOut } from '@/services/auth';
import { authedSocket } from '@/services/authSocket';
import { isFinished } from '@/services/executionState';
import { followExecution, type FollowState, type Follower, type FollowerDeps, type SocketLike } from '@/services/executionFollower';
import type { ExecutionRequest, ExecutionSnapshot } from '@/types/execution';

const MAX_CACHED = 20;

interface Entry {
  state: FollowState;
  follower: Follower | null;
}

const IDLE: FollowState = { snapshot: null, connection: 'connecting', error: null };
const entries = new Map<string, Entry>();
const listeners = new Map<string, Set<() => void>>();

const defaultDeps: FollowerDeps = {
  fetchSnapshot: getExecution,
  openSocket: (id) => {
    const url = executionSocketUrl(id);
    if (!isAuthEnabled()) return new WebSocket(url) as unknown as SocketLike;
    // React Native's WebSocket takes handshake headers as a third argument (not in the web typings).
    const Socket = WebSocket as unknown as new (url: string, protocols?: undefined, options?: { headers: Record<string, string> }) => SocketLike;
    return authedSocket(
      () => tokenForApi(),
      (token) => new Socket(url, undefined, token ? { headers: { Authorization: `Bearer ${token}` } } : undefined),
    );
  },
};
let deps = defaultDeps;

/** Forgets every execution: they belong to the account that just signed out. */
export function resetExecutions(): void {
  const followers = [...entries.values()].map((e) => e.follower);
  entries.clear();
  followers.forEach((f) => f?.stop());
}
onSignOut(resetExecutions);

/** Test seam only. */
export function setFollowerDeps(next: FollowerDeps | null): void {
  deps = next ?? defaultDeps;
}

export function getExecutionState(id: string): FollowState {
  return entries.get(id)?.state ?? IDLE;
}

export function subscribeExecution(id: string, listener: () => void): () => void {
  const set = listeners.get(id) ?? new Set();
  set.add(listener);
  listeners.set(id, set);
  return () => {
    set.delete(listener);
    if (!set.size) listeners.delete(id);
  };
}

const notify = (id: string) => listeners.get(id)?.forEach((l) => l());

function trim(): void {
  for (const [id, entry] of entries) {
    if (entries.size <= MAX_CACHED) break;
    if (!entry.follower && !listeners.has(id)) entries.delete(id);
  }
}

/** Starts following (or joins an active follower). A finished execution is served from the cache. */
export function trackExecution(id: string, initial?: ExecutionSnapshot): Promise<ExecutionSnapshot> {
  const existing = entries.get(id);
  if (existing?.follower) return existing.follower.done;
  const cached = existing?.state.snapshot ?? null;
  if (cached && !existing?.state.error && isFinished(cached)) {
    return Promise.resolve(cached);
  }
  const entry: Entry = { state: { ...IDLE, snapshot: initial ?? cached }, follower: null };
  entries.set(id, entry);
  const follower = followExecution(
    id,
    deps,
    (state) => {
      entry.state = state;
      notify(id);
    },
    entry.state.snapshot,
  );
  entry.follower = follower;
  const release = () => {
    entry.follower = null;
    trim();
  };
  follower.done.then(release, release);
  notify(id);
  return follower.done;
}

export function stopExecution(id: string): void {
  entries.get(id)?.follower?.stop();
}

/** Starts a workflow and waits for it. Returns the workflow's normal response body, or throws the same ApiError
 *  (code, status, details) the direct endpoint would have produced. Starting is never retried automatically. */
export async function runExecution<T>(
  request: ExecutionRequest,
  options: { validate: (body: unknown) => void; onStarted?: (executionId: string) => void; signal?: AbortSignal },
): Promise<T> {
  const started = await startExecution(request, options.signal);
  const id = started.execution_id;
  options.onStarted?.(id);
  const onAbort = () => stopExecution(id);
  const finished = trackExecution(id, started);
  options.signal?.addEventListener('abort', onAbort);
  if (options.signal?.aborted) onAbort();
  let snapshot: ExecutionSnapshot;
  try {
    snapshot = await finished;
  } finally {
    options.signal?.removeEventListener('abort', onAbort);
  }
  if (snapshot.status === 'failed' || snapshot.status === 'cancelled') {
    const e = snapshot.error;
    throw new ApiError(e?.message ?? 'The request failed.', e?.code ?? 'internal_error', e?.status_code, undefined, e?.details);
  }
  try {
    options.validate(snapshot.result);
  } catch {
    throw new ApiError('The server finished but sent no usable result.', 'invalid_response');
  }
  return snapshot.result as T;
}
