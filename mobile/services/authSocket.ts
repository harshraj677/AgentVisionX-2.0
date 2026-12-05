/** A WebSocket that first fetches the access token, then sends it in the handshake's Authorization header (never in the
 *  URL, which ends up in logs). Returns immediately, like the plain socket the follower expects. */
import type { SocketLike } from './executionFollower';

export function authedSocket(getToken: () => Promise<string | null>, create: (token: string | null) => SocketLike): SocketLike {
  let real: SocketLike | null = null;
  let closed = false;
  const proxy: SocketLike = {
    onmessage: null,
    onclose: null,
    onerror: null,
    close: () => {
      closed = true;
      real?.close();
    },
  };
  getToken().then(
    (token) => {
      if (closed) return;
      try {
        real = create(token);
      } catch {
        proxy.onclose?.({});
        return;
      }
      real.onmessage = (e) => proxy.onmessage?.(e);
      real.onclose = (e) => proxy.onclose?.(e);
      real.onerror = (e) => proxy.onerror?.(e);
    },
    () => {
      if (!closed) proxy.onclose?.({}); // the follower retries with backoff
    },
  );
  return proxy;
}
