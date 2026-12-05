import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';

process.env.EXPO_PUBLIC_API_URL = 'https://api.example.test';
const auth = await import('../services/auth.ts');
const api = await import('../services/api.ts');
const config = await import('../services/config.ts');
const storage = await import('../services/storage.ts');
const { authedSocket } = await import('../services/authSocket.ts');

const USER = { id: 'auth0|one', name: 'One' };
let calls;
let log;

const fakeClient = (overrides = {}) => ({
  restore: async () => USER,
  login: async () => USER,
  logout: async () => void log.push('logout'),
  getAccessToken: async (force) => (force ? 'token-new' : 'token-old'),
  clear: async () => void log.push('clear'),
  ...overrides,
});
const fail = (kind) => async () => {
  throw new auth.AuthClientError(kind);
};
const reply = (status, body) => ({ ok: status < 300, status, json: async () => body });
const refused = (code) => reply(401, { error: { code, message: 'no' } });

function serve(...replies) {
  globalThis.fetch = async (url, init) => {
    calls.push({ url, headers: init.headers ?? {} });
    return replies.length > 1 ? replies.shift() : replies[0];
  };
}

async function signIn(overrides) {
  auth.configureAuth(fakeClient(overrides));
  await auth.restoreSession();
}

beforeEach(async () => {
  calls = [];
  log = [];
  await config.setApiUrl('');
});

test('a stored session is restored; none means signed out', async () => {
  await signIn();
  assert.equal(auth.getAuthState().status, 'signed_in');
  await signIn({ restore: async () => null });
  assert.equal(auth.getAuthState().status, 'signed_out');
});

test('restoring without a connection keeps the stored credentials', async () => {
  await signIn({ restore: fail('network') });
  assert.equal(auth.getAuthState().status, 'error');
  assert.deepEqual(log, []);
});

test('login, cancelled login and logout', async () => {
  await signIn({ restore: async () => null, login: fail('cancelled') });
  await auth.login();
  assert.deepEqual([auth.getAuthState().status, auth.getAuthState().message], ['signed_out', null]);
  await signIn({ restore: async () => null });
  await auth.login();
  assert.equal(auth.getAuthState().status, 'signed_in');
  await auth.logout();
  assert.equal(auth.getAuthState().status, 'signed_out');
  assert.deepEqual(log, ['logout']);
});

test('logout ends the local session even when the provider fails', async () => {
  await signIn({ logout: fail('network') });
  await auth.logout();
  assert.equal(auth.getAuthState().status, 'signed_out');
  assert.deepEqual(log, ['clear']);
});

test('protected requests carry the token; health checks do not', async () => {
  await signIn();
  serve(reply(200, { documents: [] }));
  await api.listDocuments();
  serve(reply(200, { status: 'ok', version: '1' }));
  await api.checkHealth();
  assert.equal(calls[0].headers.Authorization, 'Bearer token-old');
  assert.equal(calls[0].headers['X-Document-Scope'], undefined);
  assert.equal(calls[1].headers.Authorization, undefined);
});

test('the token is never sent to a different server', async () => {
  await signIn();
  await config.setApiUrl('https://evil.example.test');
  serve(refused('auth_required'));
  await assert.rejects(api.listDocuments(), { code: 'auth_required' });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].headers.Authorization, undefined);
  assert.equal(auth.getAuthState().status, 'signed_in');
});

test('an expired token is renewed and the request repeated once', async () => {
  await signIn();
  serve(refused('auth_expired'), reply(200, { documents: [] }));
  assert.deepEqual(await api.listDocuments(), []);
  assert.deepEqual(calls.map((c) => c.headers.Authorization), ['Bearer token-old', 'Bearer token-new']);
});

test('a refused renewed token ends the session', async () => {
  await signIn();
  serve(refused('auth_invalid'));
  await assert.rejects(api.listDocuments(), { code: 'auth_invalid' });
  assert.equal(calls.length, 2);
  assert.equal(auth.getAuthState().status, 'signed_out');
  assert.deepEqual(log, ['clear']);
});

test('a dead refresh token signs out without sending anything; a network problem does not', async () => {
  serve(reply(200, { documents: [] }));
  await signIn({ getAccessToken: fail('network') });
  await assert.rejects(api.listDocuments(), { code: 'network_error' });
  assert.equal(auth.getAuthState().status, 'signed_in');
  await signIn({ getAccessToken: fail('signed_out') });
  await assert.rejects(api.listDocuments(), { code: 'auth_expired' });
  assert.equal(auth.getAuthState().status, 'signed_out');
  assert.equal(calls.length, 0);
});

const tick = () => new Promise((resolve) => setImmediate(resolve));

test('the socket gets the token before connecting and forwards events', async () => {
  const seen = [];
  let real;
  const socket = authedSocket(async () => 't', (token) => (real = { token, close: () => seen.push('closed') }));
  socket.onmessage = (e) => seen.push(e.data);
  await tick();
  assert.equal(real.token, 't');
  real.onmessage({ data: 'hello' });
  socket.close();
  assert.deepEqual(seen, ['hello', 'closed']);
});

test('a socket closed early never connects; a failed token reports a close', async () => {
  let created = 0;
  const create = () => (created += 1);
  authedSocket(async () => 't', create).close();
  let closed = 0;
  const failing = authedSocket(fail('network'), create);
  failing.onclose = () => (closed += 1);
  await tick();
  assert.deepEqual([created, closed], [0, 1]);
});

test('each account has its own local history', async () => {
  const conversation = (id) => ({ id, title: id, createdAt: 1, updatedAt: 1, messages: [{ id: 'm', role: 'user', content: 'x', createdAt: 1 }] });
  storage.setStorageOwner('a');
  await storage.saveConversations([conversation('for-a')]);
  storage.setStorageOwner('b');
  assert.deepEqual(await storage.loadConversations(), []);
  storage.setStorageOwner('a');
  assert.equal((await storage.loadConversations())[0].id, 'for-a');
  storage.setStorageOwner(null);
});
