/** Overview dashboard: the range maths, and the page rendered against stubbed API replies (not a live backend). */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, test, vi } from 'vitest';

import Overview from '~/app/page';
import type { ExecutionRow } from '~/lib/executions';
import { agentActivity, change, inRange, mayBeTruncated, tokensInRange } from '~/lib/overview';

const push = vi.fn();
vi.mock('next/navigation', () => ({ usePathname: () => '/', useParams: () => ({}), useRouter: () => ({ push }) }));

const NOW = Date.parse('2026-12-09T12:00:00Z');
const hours = (h: number) => new Date(NOW - h * 3_600_000).toISOString();
const row = (id: string, h: number, status = 'completed', agents: string[] = ['search']): ExecutionRow => ({ id, query: `q ${id}`, workflow: 'agents', agents, status: status as ExecutionRow['status'], startedAt: hours(h), durationMs: 2000, tokens: 10, modelCalls: 1, error: null, hasTrace: true });

describe('range maths', () => {
  const rows = [row('a', 1), row('b', 30), row('c', 100, 'failed'), row('d', 400)];
  test('keeps only executions inside the window, and the previous window separately', () => {
    expect(inRange(rows, '24h', NOW).map((r) => r.id)).toEqual(['a']);
    expect(inRange(rows, '24h', NOW, true).map((r) => r.id)).toEqual(['b']);
    expect(inRange(rows, '7d', NOW).map((r) => r.id)).toEqual(['a', 'b', 'c']);
    expect(inRange(rows, 'all', NOW)).toHaveLength(4);
    expect(inRange(rows, 'all', NOW, true)).toEqual([]);
  });
  test('percentage change exists only with a real baseline', () => {
    expect(change(3, 2)).toBe(50);
    expect(change(3, 0)).toBeNull();
  });
  test('knows when a full page of records may hide older executions', () => {
    expect(mayBeTruncated(rows, 100, NOW - 30 * 86_400_000)).toBe(true);
    expect(mayBeTruncated(rows, 4, NOW - 30 * 86_400_000)).toBe(false);
  });
  test('tokens in range sum only provider-reported days and count unreported calls', () => {
    const b = (day: number, total: number | null, un = 0) => ({ start: new Date(NOW - day * 86_400_000).toISOString(), executions: 1, by_agent: {}, input_tokens: null, output_tokens: null, total_tokens: total, model_calls: 2, calls_without_usage: un });
    const t = tokensInRange([b(0, 100), b(1, null, 2), b(10, 50)], '7d', NOW);
    expect(t.total).toBe(100);
    expect(t.unreportedCalls).toBe(2);
    expect(tokensInRange([b(1, null, 2)], '7d', NOW).total).toBeNull();
  });
  test('agent activity: all-time uses backend totals; short ranges count participation only, never invent failures', () => {
    const registry = [{ id: 'search', name: 'Search Agent' }, { id: 'writing', name: 'Writing Agent' }];
    const usage = [{ agent_id: 'search', name: 'Search Agent', uses_model: false, runs: 3, succeeded: 2, failed: 1, cancelled: 0, average_duration_ms: 1, input_tokens: null, output_tokens: null, total_tokens: null, model_calls: 0, calls_without_usage: 0 }];
    expect(agentActivity(registry, usage, [], 'all').map((a) => [a.runs, a.failed])).toEqual([[3, 1], [0, 0]]);
    const short = agentActivity(registry, usage, [row('a', 1, 'completed', ['search', 'writing']), row('b', 2)], '7d');
    expect(short.map((a) => [a.runs, a.failed, a.tokens])).toEqual([[2, null, null], [1, null, null]]);
    expect(short[0].share).toBeCloseTo(66.7, 1);
  });
});

describe('page', () => {
  beforeAll(() => {
    globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    push.mockReset();
  });
  const totals = { input_tokens: null, output_tokens: null, total_tokens: 1234, model_calls: 4, calls_without_usage: 1 };
  const live = (id: string, status: string) => ({ execution_id: id, workflow: 'agents', status, query: `question ${id}`, agents: ['search'], created_at: new Date().toISOString(), duration_ms: 1500, usage: { total_tokens: 99 }, error: null });
  const answers: Record<string, unknown> = {
    '/api/usage/summary': { totals, executions: { total: 7, completed: 5, failed: 1, cancelled: 1 }, models: [], rate_limit_errors: 0, persistence: 'sqlite', tracking_since: null, quota: [] },
    '/api/usage/agents': { agents: [{ agent_id: 'search', name: 'Search Agent', uses_model: false, runs: 6, succeeded: 5, failed: 1, cancelled: 0, average_duration_ms: 1, input_tokens: null, output_tokens: null, total_tokens: null, model_calls: 0, calls_without_usage: 0 }] },
    '/api/agents': { agents: ['search', 'research', 'analysis', 'writing', 'quality'].map((id) => ({ id, name: `${id} Agent`, enabled: true })) },
    '/api/usage/history': { bucket: 'day', buckets: [] },
    '/api/usage/executions': { executions: [] },
    '/api/executions': { executions: [live('exec_1', 'completed'), live('exec_2', 'running')], ttl_seconds: 1, persisted: true, retention_days: 7, total: 2 },
    '/health': { status: 'ok', version: '1', providers: { gemini: true, tavily: false }, privacy: { engine: 'x', ready: true }, research: { provider: 'tavily', configured: false } },
    '/api/ready': { status: 'ok', database: 'not_configured' },
  };
  const mount = () => {
    vi.stubGlobal('fetch', async (url: string) => ({ ok: true, status: 200, json: async () => answers[new URL(url).pathname] }));
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Overview /></QueryClientProvider>);
  };

  test('shows six KPIs from the real responses, honest status levels, and recent rows that open the trace', async () => {
    mount();
    const kpis = await screen.findByText('Total Tokens');
    const list = kpis.closest('dl')!;
    expect(within(list).getAllByRole('term').map((t) => t.textContent)).toEqual(['Executions', 'Successful', 'Failed', 'Running Now', 'Total Tokens', 'Average Duration']);
    const card = (label: string) => within(list).getByText(label).closest('div')!.textContent;
    expect(card('Running Now')).toContain('1');
    expect(card('Executions')).toContain('2'); // last 7 days: the two live rows, not the all-time total
    fireEvent.change(screen.getByLabelText('Date range'), { target: { value: 'all' } });
    await waitFor(() => expect(card('Executions')).toContain('7'));
    expect(card('Total Tokens')).toContain('1,234');
    expect(card('Total Tokens')).toContain('1 of 4 calls unreported');
    expect(screen.getAllByText('Not Configured')).toHaveLength(3); // database, Tavily, one provider
    const system = screen.getByText('System Status').closest('section')!;
    expect(within(system).getByText('Backend API')).toBeTruthy();
    expect(within(system).getByText('Vector store (documents)')).toBeTruthy();
    fireEvent.click(screen.getByText('question exec_1').closest('tr')!);
    expect(push).toHaveBeenCalledWith('/executions/exec_1');
    expect(screen.getByRole('link', { name: 'View All' }).getAttribute('href')).toBe('/activity');
    expect(screen.getByRole('link', { name: 'All Agents' }).getAttribute('href')).toBe('/activity');
  });

  test('a failing backend shows the error with a retry', async () => {
    vi.stubGlobal('fetch', async () => ({ ok: false, status: 500, json: async () => ({ error: { code: 'x', message: 'Server broke.' } }) }));
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Overview /></QueryClientProvider>);
    expect(await screen.findByText('Server broke.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
  });
});
