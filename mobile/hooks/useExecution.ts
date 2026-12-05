import { useCallback, useEffect, useSyncExternalStore } from 'react';

import type { FollowState } from '@/services/executionFollower';
import { getExecutionState, subscribeExecution, trackExecution } from '@/services/executionStore';

/** Live state of one execution. Mounting it recovers the graph from the server if it is not already being followed. */
export function useExecution(id: string): FollowState & { reload: () => void } {
  const subscribe = useCallback((listener: () => void) => subscribeExecution(id, listener), [id]);
  const read = useCallback(() => getExecutionState(id), [id]);
  const state = useSyncExternalStore(subscribe, read, read);

  // Failures are reported through `state.error`.
  const reload = useCallback(() => void trackExecution(id).catch(() => {}), [id]);
  useEffect(() => {
    if (!getExecutionState(id).error) reload();
  }, [id, reload]);

  return { ...state, reload };
}
