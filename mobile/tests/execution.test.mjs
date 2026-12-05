// Execution graph: state, live updates, snapshot recovery and connection failures. Runs the app's real TypeScript
// services in plain Node with a fake socket/fetch and mocked timers. The fixtures are WebSocket traffic recorded from
// the real backend pipeline (with a fake AI provider). These are NOT component or device tests.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { afterEach, mock, test } from 'node:test';

import { ApiError, executionSocketUrl, getExecution } from '../services/api.ts';
import { setApiUrl } from '../services/config.ts';
import { TIMING, followExecution } from '../services/executionFollower.ts';
import {
  applyEvent, formatDuration, formatPayload, logsForNode, mergeSnapshot, nodeAppearance, parseStreamMessage, progressOf,
  summaryOf, validateExecution,
} from '../services/executionState.ts';
import { getExecutionState, runExecution, setFollowerDeps } from '../services/executionStore.ts';
import { validateChat } from '../services/validate.ts';

const load = (name) => JSON.parse(readFileSync(new URL(`./fixtures/execution-${name}.json`, import.meta.url), 'utf8'));
const success = load('success');
const failure = load('failure');
const clone = (v) => structuredClone(v);
const eventsOf = (f) => f.messages.filter((m) => m.type === 'event').map((m) => m.event);
const baseOf = (f) => clone(f.messages[0].snapshot);
const statuses = (s) => Object.fromEntries(s.nodes.map((n) => [n.id, n.status]));
const realFetch = globalThis.fetch;

const replay = (fixture) => {
  let s = baseOf(fixture);
  for (const e of eventsOf(fixture)) {
    const r = applyEvent(s, clone(e));
    assert.equal(r.outcome, 'applied', `event ${e.seq}`);
    s = r.snapshot;
  }
  return s;
};

afterEach(() => {
  mock.timers.reset();
  setFollowerDeps(null);
  globalThis.fetch = realFetch;
});

// ---- graph state ---------------------------------------------------------------------------------------------------

test('the initial graph from the server has five nodes, all pending, joined in order', () => {
  const s = success.started;
  validateExecution(s);
  assert.deepEqual(s.nodes.map((n) => n.name),
    ['Query Input', 'Input Privacy Check', 'Context Analysis', 'Response Generation', 'Response Safety Check']);
  assert.ok(s.nodes.every((n) => n.status === 'pending' && n.input === null && n.output === null));
  assert.equal(s.edges.length, 4);
  assert.deepEqual(progressOf(s), { completed: 0, total: 5 });
});

test('each node status has its own appearance; only running has a spinner instead of an icon', () => {
  const looks = ['pending', 'running', 'completed', 'failed', 'skipped'].map(nodeAppearance);
  assert.deepEqual(looks.map((l) => l.label), ['Pending', 'Running', 'Completed', 'Failed', 'Skipped']);
  assert.deepEqual(looks.map((l) => l.tone), ['neutral', 'active', 'success', 'danger', 'muted']);
  assert.deepEqual(looks.map((l) => l.icon === null), [false, true, false, false, false]);
});

for (const [name, fixture] of [['successful', success], ['failed', failure]]) {
  test(`applying the recorded events of a ${name} run rebuilds exactly the server's final snapshot`, () => {
    assert.deepEqual(replay(fixture), fixture.final);
  });
}

test('a live replay shows the running node, then completion, only when the matching event arrives', () => {
  let s = baseOf(success);
  assert.equal(statuses(s).response_generation, 'running');
  assert.equal(summaryOf(s), 'Running: Response Generation · 3/5 done');
  for (const e of eventsOf(success)) {
    const before = statuses(s);
    s = applyEvent(s, e).snapshot;
    for (const [id, status] of Object.entries(statuses(s))) {
      if (status !== before[id]) assert.equal(e.node_id, id, 'only the node named by the event may change');
    }
  }
  assert.equal(summaryOf(s), 'Completed · 5/5 steps');
});

test('a failed run keeps completed nodes, marks the failed and skipped ones and never reports success', () => {
  const s = replay(failure);
  assert.equal(s.status, 'failed');
  assert.deepEqual(statuses(s), {
    query_input: 'completed', input_privacy: 'completed', context_analysis: 'completed',
    response_generation: 'failed', response_check: 'skipped',
  });
  assert.equal(summaryOf(s), 'Failed at Response Generation');
  assert.equal(s.result, null);
  assert.ok(logsForNode(s, 'response_generation').some((l) => l.level === 'ERROR'));
  assert.ok(logsForNode(s, 'response_generation').every((l) => l.node_id === 'response_generation'));
});

test('duplicate, old and foreign events are ignored; a missing event is reported as a gap', () => {
  const base = baseOf(success);
  const [first, second] = eventsOf(success);
  const applied = applyEvent(base, first).snapshot;
  assert.equal(applyEvent(applied, first).outcome, 'ignored');
  assert.equal(applyEvent(base, second).outcome, 'gap');
  assert.equal(applyEvent(base, { ...first, execution_id: 'exec_other' }).outcome, 'ignored');
});

test('an older snapshot never rolls the graph back', () => {
  const newer = success.final;
  assert.equal(mergeSnapshot(newer, success.started), newer);
  assert.equal(mergeSnapshot(success.started, newer), newer);
  assert.equal(mergeSnapshot(newer, { ...newer, execution_id: 'exec_other', last_seq: 999 }), newer);
});

test('malformed socket messages are rejected instead of crashing or changing state', () => {
  for (const bad of [
    undefined, 42, '', 'not json', '[1]', 'null', '{}', '{"type":"complete"}', '{"type":"snapshot","snapshot":{}}',
    '{"type":"event"}', '{"type":"event","event":{"seq":1,"execution_id":"x","event_type":"node.completed","data":{}}}',
    '{"type":"event","event":{"seq":1,"execution_id":"x","event_type":"execution.completed","data":{"execution":{"status":"great"}}}}',
    '{"type":"event","event":{"seq":1,"execution_id":"x","event_type":"hack","data":{}}}',
  ]) assert.equal(parseStreamMessage(bad), null, String(bad));
  for (const good of success.messages) assert.ok(parseStreamMessage(JSON.stringify(good)));
});

test('the inspector formatting never invents values and hides credential-named fields', () => {
  assert.equal(formatPayload(null), '');
  assert.equal(formatDuration(null), '—');
  assert.equal(formatDuration(0.2), '<1 ms');
  assert.equal(formatDuration(1500), '1.50 s');
  const text = formatPayload({ api_key: 'abc123', nested: { Authorization: 'Bearer x' }, total_tokens: 5 });
  assert.ok(!text.includes('abc123') && !text.includes('Bearer x') && text.includes('"total_tokens": 5'));
});

// ---- following: WebSocket, reconnection and snapshot recovery -------------------------------------------------------

class FakeSocket {
  closed = false;
  onmessage = null;
  onclose = null;
  onerror = null;
  close() { this.closed = true; }
  send(message) { this.onmessage?.({ data: typeof message === 'string' ? message : JSON.stringify(message) }); }
  drop(code = 1006) { this.onclose?.({ code }); }
}

const tick = async (ms = 0) => {
  if (ms) mock.timers.tick(ms);
  for (let i = 0; i < 10; i++) await new Promise((r) => setImmediate(r));
};

function harness(fixture, { initial = fixture.started, serve } = {}) {
  mock.timers.enable({ apis: ['setTimeout', 'Date'] });
  const sockets = [];
  const server = { snapshot: baseOf(fixture), error: null, fetches: 0 };
  const states = [];
  const deps = {
    fetchSnapshot: async () => {
      server.fetches += 1;
      if (server.error) throw server.error;
      return clone(serve ? serve() : server.snapshot);
    },
    openSocket: () => {
      const s = new FakeSocket();
      sockets.push(s);
      return s;
    },
  };
  const follower = followExecution(initial?.execution_id ?? fixture.final.execution_id, deps, (s) => states.push(s), initial);
  const outcome = { value: null, error: null };
  follower.done.then((v) => (outcome.value = v), (e) => (outcome.error = e));
  return { follower, sockets, server, states, outcome, last: () => states.at(-1) };
}

test('live socket events update the graph and finishing closes the socket and stops all timers', async () => {
  const h = harness(success);
  await tick();
  for (const m of success.messages) h.sockets[0].send(m);
  await tick();
  assert.deepEqual(h.outcome.value, success.final);
  assert.equal(h.last().connection, 'closed');
  assert.equal(h.last().error, null);
  assert.ok(h.states.some((s) => s.connection === 'live'));
  assert.ok(h.sockets[0].closed);
  const fetches = h.server.fetches;
  await tick(TIMING.maxWaitMs * 2);
  assert.equal(h.server.fetches, fetches);
  assert.equal(h.sockets.length, 1);
});

test('time alone never changes the graph', async () => {
  const h = harness(success);
  await tick();
  h.sockets[0].send(success.messages[0]);
  const before = statuses(h.last().snapshot);
  for (let i = 0; i < 12; i++) await tick(TIMING.safetyPollMs);
  assert.deepEqual(statuses(h.last().snapshot), before);
  h.follower.stop();
});

test('without a working WebSocket the snapshot API alone completes the graph', async () => {
  const h = harness(success);
  await tick();
  h.sockets[0].drop();
  await tick();
  assert.equal(h.outcome.value, null);
  h.server.snapshot = clone(success.final);
  await tick(TIMING.pollMs);
  assert.deepEqual(h.outcome.value, success.final);
});

test('a socket that can never be opened does not delay the polling fallback', async () => {
  mock.timers.enable({ apis: ['setTimeout', 'Date'] });
  const fetchedAt = [];
  const follower = followExecution(success.started.execution_id, {
    fetchSnapshot: async () => (fetchedAt.push(Date.now()), clone(success.started)),
    openSocket: () => { throw new Error('blocked'); },
  }, () => {}, clone(success.started));
  follower.done.catch(() => {});
  const t0 = Date.now();
  for (let i = 0; i < 30; i++) await tick(100); // three seconds, across two failed reconnects
  assert.equal(fetchedAt[0] - t0, TIMING.pollMs);
  assert.equal(fetchedAt.length, 2);
  follower.stop();
});

test('after a disconnect it reconnects with backoff and the new snapshot restores missed state', async () => {
  const h = harness(success);
  await tick();
  h.sockets[0].send(success.messages[0]);
  h.sockets[0].drop();
  await tick();
  assert.equal(h.last().connection, 'polling');
  await tick(TIMING.reconnectMs[0]);
  assert.equal(h.sockets.length, 2);
  h.sockets[1].send({ type: 'snapshot', snapshot: success.final });
  await tick();
  assert.deepEqual(h.outcome.value, success.final);
});

test('a gap in the event stream triggers a snapshot fetch', async () => {
  const h = harness(success);
  await tick();
  h.sockets[0].send(success.messages[0]);
  const fetches = h.server.fetches;
  h.server.snapshot = clone(success.final);
  h.sockets[0].send(success.messages.at(-1)); // everything in between was lost
  await tick();
  assert.equal(h.server.fetches, fetches + 1);
  assert.deepEqual(h.outcome.value, success.final);
});

test('garbage and duplicate frames are harmless', async () => {
  const h = harness(success);
  await tick();
  h.sockets[0].send(success.messages[0]);
  h.sockets[0].send('{{{');
  h.sockets[0].send({ type: 'heartbeat' });
  for (const m of success.messages.slice(1)) {
    h.sockets[0].send(m);
    h.sockets[0].send(m);
  }
  await tick();
  assert.deepEqual(h.outcome.value, success.final);
});

test('a late or reopened screen recovers the graph from the snapshot with no initial state', async () => {
  const h = harness(success, { initial: null });
  await tick();
  assert.equal(h.last().snapshot.current_node_id, 'response_generation');
  h.follower.stop();
});

test('a silent half-open socket is replaced', async () => {
  const h = harness(success);
  await tick();
  h.sockets[0].send(success.messages[0]);
  for (let i = 0; i < 6; i++) await tick(TIMING.safetyPollMs);
  assert.ok(h.sockets[0].closed);
  assert.ok(h.sockets.length > 1);
  h.follower.stop();
});

test('losing the backend shows offline while keeping the last graph, then recovers', async () => {
  const h = harness(success);
  await tick();
  h.sockets[0].send(success.messages[0]);
  h.server.error = new ApiError('Cannot reach the backend', 'network_error');
  h.sockets[0].drop();
  for (let i = 0; i < 8; i++) await tick(TIMING.pollMs);
  assert.equal(h.last().connection, 'offline');
  assert.equal(statuses(h.last().snapshot).response_generation, 'running');
  assert.equal(h.outcome.error, null);
  h.server.error = null;
  h.server.snapshot = clone(success.final);
  await tick(TIMING.pollMs);
  assert.deepEqual(h.outcome.value, success.final);
});

test('an expired or unknown execution stops with execution_not_found', async () => {
  const h = harness(success, { initial: null });
  await tick(); // the first recovery fetch succeeds
  h.server.error = new ApiError('Execution not found.', 'execution_not_found', 404); // then the server restarts
  await tick(TIMING.pollMs);
  assert.equal(h.outcome.error.code, 'execution_not_found');
  assert.equal(h.last().error.code, 'execution_not_found');
});

test('it stops waiting at the deadline without marking anything completed or failed', async () => {
  const h = harness(success);
  await tick();
  for (let waited = 0; waited <= TIMING.maxWaitMs; waited += TIMING.pollMs) await tick(TIMING.pollMs);
  assert.equal(h.outcome.error.code, 'timeout');
  assert.equal(h.last().snapshot.status, 'running');
});

// ---- store and API --------------------------------------------------------------------------------------------------

const instantDeps = (final) => ({ fetchSnapshot: async () => clone(final), openSocket: () => new FakeSocket() });
const respond = (body, status = 200) => ({ ok: status < 300, status, json: async () => body });
const chatRequest = { workflow: 'chat', chat: { messages: [{ role: 'user', content: 'hi' }], privacy_ack: true } };

test('runExecution posts once and returns the normal chat response', async () => {
  const calls = [];
  globalThis.fetch = async (url, init) => (calls.push([url, init]), respond(clone(success.started), 202));
  setFollowerDeps(instantDeps(success.final));
  let startedId;
  const result = await runExecution(chatRequest, { validate: validateChat, onStarted: (id) => (startedId = id) });
  assert.deepEqual(result, success.final.result);
  assert.equal(startedId, success.final.execution_id);
  assert.equal(calls.length, 1);
  assert.equal(calls[0][1].method, 'POST');
  assert.deepEqual(getExecutionState(startedId).snapshot, success.final);
});

test('a failed execution becomes the same ApiError the direct endpoint would give', async () => {
  globalThis.fetch = async () => respond(clone(failure.started), 202);
  setFollowerDeps(instantDeps(failure.final));
  await assert.rejects(
    runExecution(chatRequest, { validate: validateChat }),
    (e) => e instanceof ApiError && e.code === 'provider_timeout' && e.status === 504 && !!e.details.routing,
  );
});

test('a start failure or a wrong-shaped reply is an error, never a fake graph', async () => {
  globalThis.fetch = async () => respond({ error: { code: 'rate_limited', message: 'Slow down.' } }, 429);
  await assert.rejects(runExecution(chatRequest, { validate: validateChat }), (e) => e.code === 'rate_limited');
  globalThis.fetch = async () => respond({ status: 'completed' }, 202);
  await assert.rejects(runExecution(chatRequest, { validate: validateChat }), (e) => e.code === 'invalid_response');
  globalThis.fetch = async () => respond({ hello: 'world' });
  await assert.rejects(getExecution('x'), (e) => e.code === 'invalid_response');
});

test('the socket URL follows the configured backend URL, including https', async () => {
  await setApiUrl('http://192.168.1.5:8000');
  assert.equal(executionSocketUrl('exec_a'), 'ws://192.168.1.5:8000/api/executions/exec_a/ws');
  await setApiUrl('https://api.example.test');
  assert.equal(executionSocketUrl('exec_a'), 'wss://api.example.test/api/executions/exec_a/ws');
});
