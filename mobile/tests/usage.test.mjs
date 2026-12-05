// Chat run records and the usage dashboard view models and API calls, in plain Node. The fixtures are recorded from the
// real backend orchestrator with a fake AI model and fake web search. NOT component or device tests.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { afterEach, test } from 'node:test';

import { getUsageHistory, getUsageSummary } from '../services/api.ts';
import { setApiUrl } from '../services/config.ts';
import { chatHistory, runHeadline, runRecord, usageLine } from '../services/runRecord.ts';
import { agentBars, agentCards, bucketLabel, historyBars, missingNote, quotaView, tokenText } from '../services/usageView.ts';

const load = (name) => JSON.parse(readFileSync(new URL(`./fixtures/execution-${name}.json`, import.meta.url), 'utf8'));
const success = load('agents-success');
const failure = load('agents-failure');
const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

test('a finished run shows category, agents, per-agent status, time, tokens, quality and sources', () => {
  const run = runRecord(success.final);
  assert.equal(run.status, 'completed');
  assert.equal(run.category, 'general');
  assert.deepEqual(run.selected, ['Search', 'Research', 'Analysis', 'Writing', 'Quality']);
  assert.equal(run.steps[0].name, 'Query Router');
  assert.equal(run.steps.length, 8); // router, five agents, one revision of writing and quality
  assert.ok(run.steps.every((s) => s.status === 'completed' && s.durationMs != null));
  assert.equal(usageLine(run.steps.find((s) => s.nodeId === 'agent_writing').usage), 'In 10 · Out 5 · Total 15');
  assert.deepEqual([run.usage.total_tokens, run.unreported, run.revisions], [105, 0, 1]);
  assert.equal(run.quality, 'Approved');
  assert.ok(run.sources.length > 0);
  assert.match(runHeadline(run), /5 agents · completed/);
});

test('a run with a failed search shows the failure and skipped steps, without inventing tokens', () => {
  const run = runRecord(failure.final);
  assert.equal(run.steps.find((s) => s.agentId === 'search').status, 'failed');
  assert.ok(run.steps.find((s) => s.agentId === 'search').error);
  assert.equal(run.steps.find((s) => s.agentId === 'research').status, 'skipped');
  assert.equal(usageLine(run.steps.find((s) => s.agentId === 'research').usage), 'Tokens unavailable');
});

test('before the plan arrives and while agents run, the card says so', () => {
  const run = runRecord(success.messages[0].snapshot);
  assert.equal(run.usage, null);
  assert.equal(run.quality, null);
  assert.equal(runHeadline(run), 'Understanding your request…');
  assert.match(runHeadline({ ...run, status: 'running', selected: ['Search'], current: ['Search', 'Analysis'] }), /^Running: Search \+ Analysis/);
  assert.equal(runHeadline({ ...run, status: 'cancelled' }), 'Cancelled');
});

test('the saved run record survives storage as plain JSON', () => {
  const run = runRecord(success.final);
  assert.deepEqual(JSON.parse(JSON.stringify(run)), JSON.parse(JSON.stringify(runRecord(success.final))));
});

test('chat sends the latest question with earlier turns, within server limits', () => {
  const turns = Array.from({ length: 40 }, (_, i) => ({ role: i % 2 ? 'assistant' : 'user', content: `m${i}` }));
  turns.push({ role: 'user', content: 'x'.repeat(9000) });
  turns.splice(38, 1, { role: 'assistant', content: 'y'.repeat(9000) });
  const sent = chatHistory(turns);
  assert.equal(sent.query.length, 9000);
  assert.equal(sent.history.length, 30);
  assert.ok(sent.history.every((m) => m.content.length <= 8000));
  assert.deepEqual(chatHistory([{ role: 'user', content: 'hi' }]), { query: 'hi', history: [] });
});

const totals = (o = {}) => ({ input_tokens: null, output_tokens: null, total_tokens: null, model_calls: 0, calls_without_usage: 0, ...o });

test('missing usage is shown as unavailable, never zero', () => {
  assert.equal(tokenText(null, 0), 'No calls yet');
  assert.equal(tokenText(null, 3), 'Unavailable');
  assert.equal(tokenText(1234567, 3), '1,234,567');
  assert.equal(missingNote(totals()), null);
  assert.match(missingNote(totals({ model_calls: 4, calls_without_usage: 1 })), /^1 of 4/);
});

test('a quota bar exists only when the provider reported a limit', () => {
  const base = { provider: 'tavily', unit: 'credits', message: 'm', used: null, limit: null, remaining: null, available: false };
  assert.deepEqual([quotaView(base).fraction, quotaView(base).figures], [null, null]);
  const known = quotaView({ ...base, available: true, used: 250, limit: 1000, remaining: 750 });
  assert.equal(known.fraction, 0.25);
  assert.equal(known.figures, '250 of 1,000 credits used · 750 remaining');
});

test('agent cards combine usage with management information', () => {
  const usage = [
    { agent_id: 'writing', name: 'Writing Agent', uses_model: true, runs: 3, succeeded: 2, failed: 1, cancelled: 0, average_duration_ms: 1500,
      ...totals({ input_tokens: 20, output_tokens: 10, total_tokens: 30, model_calls: 3, calls_without_usage: 1 }) },
    { agent_id: 'search', name: 'Search Agent', uses_model: false, runs: 0, succeeded: 0, failed: 0, cancelled: 0, average_duration_ms: null, ...totals() },
  ];
  const registry = [
    { id: 'writing', purpose: 'Writes.', description: 'd', provider: 'gemini', models: ['flash'], enabled: true, disabled_reason: null },
    { id: 'search', purpose: 'Searches.', description: 'd', provider: 'tavily', models: [], enabled: false, disabled_reason: 'No key' },
  ];
  const [writing, search] = agentCards(usage, registry);
  assert.deepEqual([writing.total, writing.outcome, writing.averageTime, writing.model], ['30', '2 succeeded · 1 failed', '1.50 s', 'gemini · flash']);
  assert.match(writing.note, /^1 of 3/);
  assert.deepEqual([search.outcome, search.averageTime, search.enabled, search.disabledReason], ['No runs yet', '—', false, 'No key']);
  assert.deepEqual(agentBars(usage).map((b) => [b.key, b.size]), [['writing', 1]]);
});

test('chart bars are scaled to the largest period and mark partial totals', () => {
  const bars = historyBars(
    [
      { start: '2026-12-01', executions: 1, by_agent: {}, ...totals({ total_tokens: 50, model_calls: 2 }) },
      { start: '2026-12-02', executions: 2, by_agent: {}, ...totals({ total_tokens: 100, model_calls: 3, calls_without_usage: 1 }) },
    ],
    'day',
  );
  assert.deepEqual(bars.map((b) => b.size), [0.5, 1]);
  assert.equal(bars[1].value, '100 (partial) · 2 runs');
  assert.equal(bucketLabel('2026-12-01', 'month'), 'Dec 2026');
  assert.equal(bucketLabel('2026-11-30', 'week'), 'Week of 30 Nov');
});

const answer = (body) => {
  const calls = [];
  globalThis.fetch = async (url) => {
    calls.push(String(url));
    return { ok: true, status: 200, json: async () => body };
  };
  return calls;
};

test('usage calls reach the usage API and reject a reply that is not usage data', async () => {
  await setApiUrl('http://server.test:8000');
  const calls = answer({ buckets: [] });
  await getUsageHistory('week', 330);
  assert.equal(calls[0], 'http://server.test:8000/api/usage/history?bucket=week&tz_offset_minutes=330');
  answer({ hello: 'captive portal' });
  await assert.rejects(getUsageSummary(), (e) => e.code === 'invalid_response');
});
