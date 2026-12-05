/** One shared connection per execution, using the same follower as the mobile app (WebSocket, sequence-gap recovery,
 *  reconnect and polling fallback). The connection closes when nothing is watching it any more. */
import { useMemo, useSyncExternalStore } from 'react';

import { authedSocket } from '@/services/authSocket';
import { followExecution, type FollowState, type Follower, type FollowerDeps, type SocketLike } from '@/services/executionFollower';
import type { ExecutionSnapshot } from '@/types/execution';

import { accessToken, api } from './api';
import { API_URL } from './config';

const WS_PROTOCOL = 'agentvision.v1';

export const socketUrl = (executionId: string) =>
  `${API_URL.replace(/^http/i, 'ws')}/api/executions/${encodeURIComponent(executionId)}/ws`;

/** The token travels as a subprotocol (browsers cannot set handshake headers), never in the URL. */
export const socketProtocols = (token: string | null): string[] | undefined =>
  token ? [WS_PROTOCOL, `bearer.${token}`] : undefined;

const deps: FollowerDeps = {
  fetchSnapshot: api.execution,
  openSocket: (executionId) =>
    authedSocket(accessToken, (token) => new WebSocket(socketUrl(executionId), socketProtocols(token)) as unknown as SocketLike),
};

interface Entry {
  state: FollowState;
  follower: Follower;
  holders: number;
  listeners: Set<() => void>;
}

const IDLE: FollowState = { snapshot: null, connection: 'connecting', error: null };
const entries = new Map<string, Entry>();

/** Starts or joins following. Call `release` when done watching. */
export function hold(executionId: string, initial?: ExecutionSnapshot) {
  let entry = entries.get(executionId);
  if (!entry) {
    const created = { state: { ...IDLE, snapshot: initial ?? null }, holders: 0, listeners: new Set<() => void>() } as unknown as Entry;
    entries.set(executionId, created);
    created.follower = followExecution(
      executionId,
      deps,
      (state) => {
        created.state = state;
        created.listeners.forEach((l) => l());
      },
      initial ?? null,
    );
    created.follower.done.catch(() => {});
    entry = created;
  }
  const held = entry;
  held.holders += 1;
  let released = false;
  return {
    done: held.follower.done,
    release: () => {
      if (released) return;
      released = true;
      held.holders -= 1;
      if (held.holders === 0) {
        if (entries.get(executionId) === held) entries.delete(executionId);
        held.follower.stop();
      }
    },
  };
}

export function useLiveExecution(executionId: string | null | undefined): FollowState {
  const store = useMemo(
    () => ({
      subscribe: (listener: () => void) => {
        if (!executionId) return () => {};
        const handle = hold(executionId);
        const entry = entries.get(executionId)!;
        entry.listeners.add(listener);
        listener();
        return () => {
          entry.listeners.delete(listener);
          handle.release();
        };
      },
      get: () => (executionId ? (entries.get(executionId)?.state ?? IDLE) : IDLE),
    }),
    [executionId],
  );
  return useSyncExternalStore(store.subscribe, store.get, () => IDLE);
}
