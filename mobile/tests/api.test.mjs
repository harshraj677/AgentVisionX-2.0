// SERVICE-level tests: they run the app's real TypeScript services (services/api.ts, config.ts, documentScope.ts,
// constants/documents.ts) in plain Node with a fake `fetch` and in-memory stubs for the native modules
// (tests/helpers). They are NOT component, UI or device tests: no React Native runtime is involved.
import assert from 'node:assert/strict';
import { afterEach, beforeEach, mock, test } from 'node:test';

import storage, { state as storageState } from '@react-native-async-storage/async-storage';

import { describeError, documentErrorMessage } from '../constants/documents.ts';
import {
  ApiError, askDocuments, checkHealth, checkReady, deleteDocument, listDocuments, runResearch, sendChat, uploadDocument,
} from '../services/api.ts';
import { getApiUrl, initApiUrl, setApiUrl } from '../services/config.ts';
import { getDocumentScope } from '../services/documentScope.ts';

const URL_OK = 'http://192.168.1.5:8000';
const realFetch = globalThis.fetch;

const reply = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
const htmlReply = (status = 200) => ({ ok: status < 300, status, json: async () => { throw new SyntaxError('Unexpected token <'); } });
const hangUntilAborted = (_url, init) =>
  new Promise((_, reject) => init.signal.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), { name: 'AbortError' }))));

function fakeFetch(handler) {
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url, init });
    return handler(url, init);
  };
  return calls;
}

beforeEach(async () => {
  storageState.failing = false;
  await setApiUrl(URL_OK);
});
afterEach(() => {
  globalThis.fetch = realFetch;
  mock.timers.reset();
});

const health = { status: 'ok', version: '0.7.0', providers: { gemini: true }, privacy: { engine: 'presidio', ready: true } };
const chat = { message: { role: 'assistant', content: 'Hi' }, metadata: { request_id: 'r1' } };

// ---- request(): the happy path and every failure class ----------------------------------------------------------------

test('a valid reply is returned and the request goes to the configured backend URL', async () => {
  const calls = fakeFetch(() => reply(200, health));
  assert.deepEqual(await checkHealth(), health);
  assert.equal(calls[0].url, `${URL_OK}/health`);
  assert.equal(calls[0].init.method, 'GET');
});

test('a 200 that is not JSON (captive portal / wrong server) becomes invalid_response, not a crash', async () => {
  fakeFetch(() => htmlReply(200));
  await assert.rejects(checkHealth(), (e) => e instanceof ApiError && e.code === 'invalid_response' && /Backend URL/.test(e.message));
});

test('a 200 with the wrong shape becomes invalid_response for chat, health, readiness and the document list', async () => {
  for (const [call, bad] of [
    [() => sendChat([{ role: 'user', content: 'x' }]), { message: 'nope' }],
    [() => checkHealth(), { status: 'down' }],
    [() => checkReady(), { status: 'ok', database: 'weird' }],
    [() => listDocuments(), { documents: 'x' }],
  ]) {
    fakeFetch(() => reply(200, bad));
    await assert.rejects(call(), (e) => e instanceof ApiError && e.code === 'invalid_response');
  }
});

test('backend error bodies are mapped to ApiError with code, status, request id and details', async () => {
  fakeFetch(() => reply(503, { error: { code: 'documents_database_unavailable', message: 'down', request_id: 'abc', details: { x: 1 } } }));
  await assert.rejects(listDocuments(), (e) =>
    e instanceof ApiError && e.code === 'documents_database_unavailable' && e.status === 503 && e.requestId === 'abc' && e.details?.x === 1);
});

test('an error status with a non-JSON body still yields a usable error', async () => {
  fakeFetch(() => htmlReply(502));
  await assert.rejects(checkHealth(), (e) => e.code === 'http_error' && e.status === 502 && /HTTP 502/.test(e.message));
});

test('an unreachable backend becomes network_error with advice that matches the URL in use', async () => {
  fakeFetch(() => { throw new TypeError('Network request failed'); });
  await assert.rejects(checkHealth(), (e) => e.code === 'network_error' && e.message.includes(URL_OK) && /same Wi-Fi/.test(e.message));
  await setApiUrl('http://10.0.2.2:8000');
  await assert.rejects(checkHealth(), (e) => /only works in the Android emulator/.test(e.message));
  await setApiUrl('http://localhost:8000');
  await assert.rejects(checkHealth(), (e) => /phone itself/.test(e.message));
});

test('a request that gets no answer times out with an actionable message', async () => {
  mock.timers.enable({ apis: ['setTimeout'] });
  fakeFetch(hangUntilAborted);
  const pending = checkHealth(); // 6 s timeout
  mock.timers.tick(6000);
  await assert.rejects(pending, (e) => e.code === 'timeout' && e.message.includes(URL_OK) && /same Wi-Fi/.test(e.message));
});

test('stopping the wait is reported as cancelled, not as a timeout or a network error', async () => {
  fakeFetch(hangUntilAborted);
  const controller = new AbortController();
  const pending = runResearch({ question: 'q', privacy_ack: true }, controller.signal);
  controller.abort();
  await assert.rejects(pending, (e) => e.code === 'cancelled');
  fakeFetch(hangUntilAborted);
  const c2 = new AbortController();
  const pendingAsk = askDocuments({ question: 'q', document_ids: ['a'], privacy_ack: true }, c2.signal);
  c2.abort();
  await assert.rejects(pendingAsk, (e) => e.code === 'cancelled');
});

test('delete accepts an empty 204 reply', async () => {
  const calls = fakeFetch(() => ({ ok: true, status: 204, json: async () => { throw new SyntaxError('empty'); } }));
  await deleteDocument('id with/slash');
  assert.equal(calls[0].init.method, 'DELETE');
  assert.ok(calls[0].url.endsWith('/api/documents/id%20with%2Fslash')); // the id is encoded, never injected into the path
});

// ---- document scope header -----------------------------------------------------------------------------------------------

test('every document call carries the same random 256-bit scope key; other calls do not', async () => {
  const calls = fakeFetch(() => reply(200, { documents: [] }));
  await listDocuments();
  await listDocuments();
  const scope = calls[0].init.headers['X-Document-Scope'];
  assert.match(scope, /^[0-9a-f]{64}$/);
  assert.equal(calls[1].init.headers['X-Document-Scope'], scope);
  assert.equal(await getDocumentScope(), scope);
  const c2 = fakeFetch(() => reply(200, health));
  await checkHealth();
  assert.equal(c2[0].init.headers, undefined); // health never gets the scope
});

test('upload sends multipart with the scope header and no JSON content type', async () => {
  const calls = fakeFetch(() => reply(201, { id: 'd1' }));
  await uploadDocument({ uri: 'file:///x.txt', name: 'x.txt', mimeType: 'text/plain' });
  assert.ok(calls[0].init.body instanceof FormData);
  assert.match(calls[0].init.headers['X-Document-Scope'], /^[0-9a-f]{64}$/);
  assert.equal(calls[0].init.headers['Content-Type'], undefined); // fetch must set the multipart boundary itself
});

// ---- saved Backend URL ------------------------------------------------------------------------------------------------

test('a saved Backend URL is loaded normalised at start-up, and unusable saved values are ignored', async () => {
  await storage.setItem('agentvision.apiUrl.v1', '192.168.9.9:8000/'); // saved by an older version, no scheme
  await initApiUrl();
  assert.equal(getApiUrl(), 'http://192.168.9.9:8000');
  await setApiUrl('http://keep.me:8000');
  await storage.setItem('agentvision.apiUrl.v1', 'ftp://bad value');
  await initApiUrl();
  assert.equal(getApiUrl(), 'http://keep.me:8000'); // not replaced by garbage
});

test('storage failures never break the app: the URL still applies for this session', async () => {
  storageState.failing = true;
  await setApiUrl('http://10.1.1.1:8000');
  assert.equal(getApiUrl(), 'http://10.1.1.1:8000');
  await initApiUrl(); // must not throw
});

// ---- error mapping shown to the user ---------------------------------------------------------------------------------------

test('known backend codes map to readable messages; unknown codes keep the server message; nothing leaks internals', () => {
  assert.match(describeError(new ApiError('raw', 'documents_database_unavailable')).message, /database is unavailable/);
  assert.match(describeError(new ApiError('raw', 'embedding_timeout')).message, /timed out/);
  assert.equal(describeError(new ApiError('Server said this', 'some_new_code')).message, 'Server said this');
  assert.equal(describeError(new Error('boom')).message, 'boom');
  assert.equal(describeError('weird').message, 'Something went wrong.');
  assert.equal(documentErrorMessage(null), 'Something went wrong.');
  assert.match(documentErrorMessage('indexing_interrupted'), /interrupted/);
});

test('a wait stopped before the request starts never hits the network (it used to hang until the timeout)', async () => {
  const calls = fakeFetch(hangUntilAborted);
  const controller = new AbortController();
  controller.abort();
  await assert.rejects(askDocuments({ question: 'q', document_ids: ['a'], privacy_ack: true }, controller.signal), (e) => e.code === 'cancelled');
  await assert.rejects(runResearch({ question: 'q', privacy_ack: true }, controller.signal), (e) => e.code === 'cancelled');
  assert.equal(calls.length, 0);
});
