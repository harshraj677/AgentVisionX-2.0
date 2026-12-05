/** Sign-in state and access tokens. No native imports: the Auth0 SDK sits behind `AuthProviderClient`
 *  (services/auth0Client.ts), so this logic runs in plain Node tests. With no client registered, sign-in is off and the
 *  app behaves as it did for a development (dev_header) backend. Tokens are never logged or kept here. */

export interface AuthUser {
  id: string; // the subject; separates on-device data between accounts
  name?: string;
}

export type AuthErrorKind = 'signed_out' | 'network' | 'cancelled' | 'failed';

/** `signed_out`: the stored session is gone or was refused. `network`: provider unreachable; keep the session. */
export class AuthClientError extends Error {
  kind: AuthErrorKind;
  constructor(kind: AuthErrorKind) {
    super(kind);
    this.kind = kind;
  }
}

export interface AuthProviderClient {
  restore: () => Promise<AuthUser | null>;
  login: () => Promise<AuthUser>;
  logout: () => Promise<void>;
  /** A usable access token, renewed with the refresh token when needed. */
  getAccessToken: (forceRefresh: boolean) => Promise<string>;
  clear: () => Promise<void>;
}

export interface AuthState {
  status: 'disabled' | 'loading' | 'signed_out' | 'signed_in' | 'error';
  user: AuthUser | null;
  busy: boolean;
  message: string | null;
}

let client: AuthProviderClient | null = null;
let state: AuthState = { status: 'disabled', user: null, busy: false, message: null };
const listeners = new Set<() => void>();
const signOutHandlers = new Set<() => void>();

function set(patch: Partial<AuthState>): void {
  state = { ...state, ...patch };
  listeners.forEach((l) => l());
}

export const getAuthState = (): AuthState => state;
export const isAuthEnabled = (): boolean => client !== null;

export function subscribeAuth(listener: () => void): () => void {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

/** Runs whenever a session ends, so cached data of that account can be dropped. */
export function onSignOut(handler: () => void): void {
  signOutHandlers.add(handler);
}

function signedOut(message: string | null): void {
  signOutHandlers.forEach((h) => h());
  set({ status: 'signed_out', user: null, busy: false, message });
}

export function configureAuth(next: AuthProviderClient | null): void {
  client = next;
  set({ status: next ? 'loading' : 'disabled', user: null, busy: false, message: null });
}

/** A configuration problem that makes sign-in impossible. */
export function failAuthSetup(message: string): void {
  set({ status: 'error', user: null, message });
}

export async function restoreSession(): Promise<void> {
  if (!client) return;
  set({ status: 'loading', message: null });
  try {
    const user = await client.restore();
    if (user) set({ status: 'signed_in', user });
    else signedOut(null);
  } catch (e) {
    if (e instanceof AuthClientError && e.kind === 'network') {
      set({ status: 'error', message: 'Could not restore your session: no connection. Try again.' });
    } else {
      await client.clear().catch(() => {});
      signedOut('Your session ended. Sign in again.');
    }
  }
}

export async function login(): Promise<void> {
  if (!client || state.busy) return;
  set({ busy: true, message: null });
  try {
    const user = await client.login();
    set({ status: 'signed_in', user, busy: false });
  } catch (e) {
    const cancelled = e instanceof AuthClientError && e.kind === 'cancelled';
    set({ status: 'signed_out', busy: false, message: cancelled ? null : 'Sign-in did not complete. Try again.' });
  }
}

/** Always ends the local session, even if the provider could not be reached. */
export async function logout(): Promise<void> {
  if (!client || state.busy) return;
  set({ busy: true });
  try {
    await client.logout();
  } catch {
    await client.clear().catch(() => {});
  }
  signedOut(null);
}

/** The server refused a freshly renewed token, or the refresh token is dead. */
export async function expireSession(): Promise<void> {
  if (!client || state.status !== 'signed_in') return;
  signedOut('The server did not accept your sign-in. Sign in again.');
  await client.clear().catch(() => {});
}

/** The token for the next request, or null when sign-in is off or nobody is signed in. */
export async function getAccessToken(forceRefresh = false): Promise<string | null> {
  if (!client || state.status !== 'signed_in') return null;
  try {
    return await client.getAccessToken(forceRefresh);
  } catch (e) {
    if (e instanceof AuthClientError && e.kind === 'signed_out') await expireSession();
    throw e;
  }
}
