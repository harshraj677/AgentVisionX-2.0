// Multi-agent executions in the app: event handling, parallel layout, view models of the agent detail and summary,
// reconnect and snapshot recovery, cancellation. Runs the app's real TypeScript services in plain Node. The fixtures are
// recorded from the real backend orchestrator with a fake AI model and fake web search. NOT component or device tests.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { afterEach, mock, test } from 'node:test';

import { agentDetail, runSummary, tokensLabel } from '../services/agentView.ts';
import { cancelExecution } from '../services/api.ts';
import { setApiUrl } from '../services/config.ts';
import { TIMING, followExecution } from '../services/executionFollower.ts';
import {
  applyEvent, dependencyNames, isFinished, layersOf, nodeAppearance, parseStreamMessage, summaryOf, validateExecution,
} from '../services/executionState.ts';
import { validateAgentResult } from '../services/validate.ts';

const load = (name) => JSON.parse(readFileSync(new URL(`./fixtures/execution-${name}.json`, import.meta.url), 'utf8'));
const success = load('agents-success');
const failure = load('agents-failure');
const eventsOf = (f) => f.messages.filter((m) => m.type === 'event').map((m) => m.event);
const baseOf = (f) => structuredClone(f.messages[0].snapshot);
const nodeOf = (s, id) => s.nodes.find((n) => n.id === id);
const realFetch = globalThis.fetch;

afterEach(() => {
  mock.timers.reset();
  globalThis.fetch = realFetch;
});

const replay = (fixture, seen = () => {}) => {
  let s = baseOf(fixture);
  for (const event of eventsOf(fixture)) {
    const message = parseStreamMessage(JSON.stringify({ type: 'event', event }));
    assert.ok(message, `event ${event.event_type} was not understood`);
    const r = applyEvent(s, message.event);
    assert.equal(r.outcome, 'applied', `event ${event.seq} ${event.event_type}`);
    s = r.snapshot;
    seen(s, event);
  }
  return s;
};

for (const [name, fixture] of [['successful', success], ['failed', failure]]) {
  test(`replaying a ${name} multi-agent run rebuilds exactly the server's final snapshot`, () => {
    validateExecution(fixture.final);
    assert.deepEqual(replay(fixture), fixture.final);
  });
}

test('the graph grows when the plan arrives, and again for a revision', () => {
  const sizes = [];
  replay(success, (s, e) => e.event_type === 'orchestration.plan_created' && sizes.push(s.nodes.length));
  assert.equal(baseOf(success).nodes.length, 3);
  assert.deepEqual(sizes, [9, 11]);
});

test('queued and running states are shown as they happen', () => {
  const labels = new Set();
  let together = 0;
  replay(success, (s) => {
    s.nodes.forEach((n) => labels.add(nodeAppearance(n.status).label));
    together = Math.max(together, s.nodes.filter((n) => n.status === 'running').length);
  });
  assert.ok(labels.has('Queued') && labels.has('Running') && labels.has('Completed'));
  assert.ok(together >= 1);
  const two = structuredClone(success.final);
  two.status = 'running';
  nodeOf(two, 'agent_search').status = nodeOf(two, 'agent_analysis').status = 'running';
  assert.match(summaryOf(two), /^Running: Search Agent \+ Analysis Agent/);
});

test('parallel branches share a layer and dependencies are named', () => {
  const layers = layersOf(success.final).map((layer) => layer.map((n) => n.id));
  assert.deepEqual(layers.slice(0, 3), [['query_input'], ['input_privacy'], ['agent_routing']]);
  assert.deepEqual(layers[3], ['agent_search', 'agent_analysis']);
  assert.deepEqual(layers.at(-1), ['final_response']);
  assert.deepEqual(dependencyNames(success.final, 'agent_writing').sort(), ['Analysis Agent', 'Research Agent']);
});

test('a linear chat graph still has one node per layer', () => {
  assert.ok(layersOf(load('success').final).every((layer) => layer.length === 1));
});

test('failed and skipped agents render as such and nothing claims success', () => {
  const s = replay(failure);
  assert.equal(s.status, 'failed');
  assert.equal(nodeOf(s, 'agent_search').status, 'failed');
  assert.equal(nodeOf(s, 'agent_research').status, 'skipped');
  assert.equal(nodeOf(s, 'agent_analysis').status, 'completed');
  assert.match(summaryOf(s), /^Failed at Search Agent/);
  assert.equal(runSummary(s).response, null);
  assert.equal(runSummary(s).quality, null);
});

test('agent detail shows input, output, duration, tokens, sources, logs and errors from the server only', () => {
  const s = success.final;
  const search = agentDetail(s, nodeOf(s, 'agent_search'));
  assert.equal(search.inputSummary, 'The query only');
  assert.equal(search.sources.length, 2);
  assert.equal(search.tokens, 'Not available'); // a web search reports no tokens
  assert.ok(search.logs.length && search.logs.every((l) => l.node_id === 'agent_search'));
  const writing = agentDetail(s, nodeOf(s, 'agent_writing'));
  assert.match(writing.inputSummary, /Search, Research, Analysis/);
  assert.equal(writing.tokens, '15 (provider-reported)');
  assert.equal(writing.outputSummary, 'Draft one [1]');
  const skipped = agentDetail(failure.final, nodeOf(failure.final, 'agent_research'));
  assert.equal(skipped.outputSummary, null);
  assert.equal(skipped.inputSummary, null);
  assert.equal(skipped.duration, '—');
  assert.equal(tokensLabel(null), 'Not available');
});

test('the execution summary reports agents, response, quality, revisions and usage', () => {
  validateAgentResult(success.final.result);
  const s = runSummary(success.final);
  assert.equal(s.selected, 'Search, Research, Analysis, Writing, Quality');
  assert.equal(s.response, 'Draft two [1]');
  assert.equal(s.qualityOk, true);
  assert.equal(s.revisions, 1);
  assert.match(s.tokens, /provider-reported/);
  const rejected = structuredClone(success.final);
  rejected.result.quality = { status: 'rejected', approved: false, revisions: 1, review: { ...rejected.result.quality.review, missing_information: ['Gap'] } };
  assert.equal(runSummary(rejected).qualityOk, false);
  assert.deepEqual(runSummary(rejected).qualityNotes, ['Gap']);
  assert.throws(() => validateAgentResult({ response: 'x' }));
});

test('a cancelled execution is finished and its nodes say so', () => {
  const s = structuredClone(success.final);
  s.status = 'cancelled';
  nodeOf(s, 'agent_writing').status = 'cancelled';
  validateExecution(s);
  assert.equal(isFinished(s), true);
  assert.equal(nodeAppearance('cancelled').label, 'Cancelled');
  assert.match(summaryOf(s), /^Cancelled/);
});

test('cancelling posts to the cancel route and validates the snapshot', async () => {
  setApiUrl('http://backend.test:8000');
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push([url, init.method]);
    return new Response(JSON.stringify({ ...success.final, status: 'cancelled' }), { status: 200 });
  };
  const snapshot = await cancelExecution(success.final.execution_id);
  assert.equal(snapshot.status, 'cancelled');
  assert.deepEqual(calls[0], [`http://backend.test:8000/api/executions/${success.final.execution_id}/cancel`, 'POST']);
});

const settle = async () => {
  for (let i = 0; i < 10; i += 1) await Promise.resolve();
};

test('after missed events and a dropped socket, a snapshot recovers the run', async () => {
  mock.timers.enable({ apis: ['setTimeout', 'Date'] });
  const sockets = [];
  let server = baseOf(success);
  const id = server.execution_id;
  let state;
  const follower = followExecution(
    id,
    {
      fetchSnapshot: async () => structuredClone(server),
      openSocket: () => {
        const s = { onmessage: null, onclose: null, onerror: null, close() {} };
        sockets.push(s);
        return s;
      },
    },
    (next) => (state = next),
    server,
  );
  const send = (message) => sockets.at(-1).onmessage({ data: JSON.stringify(message) });
  send({ type: 'snapshot', snapshot: server });
  server = success.final;
  send({ type: 'event', event: eventsOf(success)[5] }); // a gap: events 1-5 never arrived
  await settle();
  assert.equal((await follower.done).status, 'completed');
  assert.equal(state.snapshot.nodes.length, 11);
});

test('a dropped socket reconnects and the new snapshot wins', async () => {
  mock.timers.enable({ apis: ['setTimeout', 'Date'] });
  const sockets = [];
  const first = baseOf(success);
  const follower = followExecution(
    first.execution_id,
    {
      fetchSnapshot: async () => structuredClone(first),
      openSocket: () => {
        const s = { onmessage: null, onclose: null, onerror: null, close() {} };
        sockets.push(s);
        return s;
      },
    },
    () => {},
    first,
  );
  sockets[0].onclose({ code: 1006 });
  await settle();
  mock.timers.tick(TIMING.reconnectMs[0]);
  assert.equal(sockets.length, 2);
  sockets[1].onmessage({ data: JSON.stringify({ type: 'snapshot', snapshot: success.final }) });
  assert.equal((await follower.done).status, 'completed');
});
