// Component and logic tests for the web app. MOCKED: the backend is a stub fetch/hook; the execution snapshots are
// recordings from the real orchestrator with a fake AI model. No real provider, Auth0 tenant or browser layout.
import { readFileSync } from 'node:fs';
import path from 'node:path';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, test, vi } from 'vitest';

import type { ExecutionSnapshot } from '@/types/execution';

import ChatPage from '~/app/chat/page';
import Usage from '~/app/usage/page';
import { layout, WorkflowGraph } from '~/components/graph';
import { Markdown } from '~/components/markdown';
import { SessionContext } from '~/components/providers';
import { Shell } from '~/components/shell';
import { NodeDetail } from '~/components/trace';
import { api, setTokenGetter } from '~/lib/api';
import { ChatProvider } from '~/lib/chat';
import { averageDuration, filterExecutions, mergeExecutions, outcomesByDay } from '~/lib/executions';
import { socketProtocols, socketUrl } from '~/lib/live';

vi.mock('next/navigation', () => ({ usePathname: () => '/', useParams: () => ({}) }));

const load = (name: string) =>
  JSON.parse(readFileSync(path.resolve(__dirname, `../../mobile/tests/fixtures/execution-${name}.json`), 'utf8'));
const success = load('agents-success');
const failure = load('agents-failure');
const done = success.final as ExecutionSnapshot;

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  Object.assign(window, { DOMMatrixReadOnly: class { m22 = 1; } });
  window.matchMedia ??= () => ({ matches: false }) as MediaQueryList;
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  setTokenGetter(null);
  localStorage.clear();
});

const withQueries = (ui: React.ReactNode) => (
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>
);

const stubFetch = (reply: (url: string, init?: RequestInit) => [number, unknown]) => {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const [status, body] = reply(url, init);
    return { ok: status < 400, status, json: async () => body };
  });
  return calls;
};

describe('workflow graph', () => {
  test('draws exactly the server nodes and edges, left to right, with parallel steps in one column', () => {
    const { nodes, edges } = layout(done, null);
    expect(nodes.map((n) => n.id).sort()).toEqual(done.nodes.map((n) => n.id).sort());
    expect(edges.map((e) => e.id)).toEqual(done.edges.map((e) => e.id));
    const x = (id: string) => nodes.find((n) => n.id === id)!.position.x;
    expect(x('agent_search')).toBe(x('agent_analysis')); // independent in this recording
    expect(x('agent_research')).toBeGreaterThan(x('agent_search'));
  });

  test('does not add agents that were not planned', () => {
    const first = success.messages[0].snapshot as ExecutionSnapshot;
    expect(layout(first, null).nodes).toHaveLength(first.nodes.length);
  });

  test('renders each step with its status and reports selection', () => {
    const onSelect = vi.fn();
    render(
      <div style={{ width: 800, height: 500 }}>
        <WorkflowGraph snapshot={failure.final} selected={null} onSelect={onSelect} />
      </div>,
    );
    const search = screen.getByRole('button', { name: 'Search Agent: failed', hidden: true });
    expect(screen.getByRole('button', { name: 'Research Agent: skipped', hidden: true })).toBeTruthy();
    fireEvent.click(search);
    expect(onSelect).toHaveBeenCalledWith('agent_search');
  });

  test('a status update changes what is drawn', () => {
    const running = structuredClone(done);
    running.nodes.find((n) => n.id === 'agent_writing')!.status = 'running';
    const view = render(<WorkflowGraph snapshot={running} selected={null} onSelect={() => {}} />);
    expect(screen.getByRole('button', { name: 'Writing Agent: running', hidden: true })).toBeTruthy();
    view.rerender(<WorkflowGraph snapshot={done} selected={null} onSelect={() => {}} />);
    expect(screen.getByRole('button', { name: 'Writing Agent: completed', hidden: true })).toBeTruthy();
  });
});

describe('node detail panel', () => {
  const detail = (snapshot: ExecutionSnapshot, id: string) =>
    render(<NodeDetail snapshot={snapshot} node={snapshot.nodes.find((n) => n.id === id)!} />);

  test('shows model, tokens, input, output and sources', () => {
    detail(done, 'agent_research');
    expect(screen.getByText('gemini/test-model')).toBeTruthy();
    expect(screen.getByText('15')).toBeTruthy();
    for (const heading of ['Input', 'Output', 'Sources', 'Logs']) expect(screen.getByRole('heading', { name: heading })).toBeTruthy();
  });

  test('shows the real error, and no token numbers for web search', () => {
    detail(failure.final, 'agent_search');
    expect(screen.getByRole('alert').textContent).toContain('research_auth_error');
    expect(screen.getAllByText('No model call')).toHaveLength(3);
  });

  test('unreported tokens read Unavailable, not zero', () => {
    const copy = structuredClone(done);
    copy.nodes.find((n) => n.id === 'agent_writing')!.usage = null;
    detail(copy, 'agent_writing');
    expect(screen.getAllByText('Unavailable')).toHaveLength(3);
  });
});

describe('chat', () => {
  const type = (text: string) => {
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: text } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
  };
  const page = () => render(<ChatProvider userId="test"><ChatPage /></ChatProvider>);

  test('sends the question to the agents workflow without pre-acknowledging privacy, then asks before resending', async () => {
    const calls = stubFetch(() => [422, { error: { code: 'privacy_confirmation_required', message: 'May contain personal information.' } }]);
    page();
    type('Email Sam');
    await screen.findByRole('alertdialog');
    const first = JSON.parse(calls[0].init!.body as string);
    expect(first).toMatchObject({ workflow: 'agents', agents: { query: 'Email Sam', privacy_ack: false, history: [] } });
    fireEvent.click(screen.getByRole('button', { name: 'Send anyway' }));
    await waitFor(() => expect(calls.length).toBe(2));
    expect(JSON.parse(calls[1].init!.body as string).agents.privacy_ack).toBe(true);
  });

  test('an unreachable backend is explained and can be retried', async () => {
    vi.stubGlobal('fetch', async () => {
      throw new TypeError('offline');
    });
    page();
    type('hello');
    expect((await screen.findByRole('alert')).textContent).toContain('Cannot reach the backend');
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
  });

  test('model output cannot inject HTML or load images, and links open safely', () => {
    const { container } = render(<Markdown>{'<img src=x onerror=alert(1)> ![t](http://evil.test/p.png) [a](https://ok.test) `code`'}</Markdown>);
    expect(container.querySelector('img')).toBeNull();
    const link = screen.getByRole('link', { name: 'a' });
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');
    expect(container.querySelector('code')).toBeTruthy();
  });
});

describe('usage page', () => {
  const totals = { input_tokens: null, output_tokens: null, total_tokens: null, model_calls: 2, calls_without_usage: 2 };
  const answers: Record<string, unknown> = {
    '/api/usage/summary': {
      totals, executions: { total: 1, completed: 1, failed: 0, cancelled: 0 }, models: [], rate_limit_errors: 0, persistence: 'sqlite', tracking_since: null,
      quota: [{ provider: 'gemini', available: false, message: 'Not reported.', unit: null, used: null, limit: null, remaining: null }],
    },
    '/api/usage/agents': { agents: [] },
    '/api/agents': { agents: [] },
  };

  test('shows unavailable figures and quota honestly, and an empty chart state', async () => {
    stubFetch((url) => [200, answers[new URL(url).pathname] ?? { bucket: 'day', buckets: [] }]);
    render(withQueries(<Usage />));
    expect(await screen.findByText(/2 of 2 model calls reported no usage/)).toBeTruthy();
    expect(screen.getAllByText('Unavailable').length).toBeGreaterThanOrEqual(5);
    expect(screen.getByText('Not supported')).toBeTruthy();
    expect(await screen.findByText('No provider-reported token usage yet.')).toBeTruthy();
  });

  test('shows the server error with a retry', async () => {
    stubFetch(() => [401, { error: { code: 'auth_required', message: 'Sign in to use this endpoint.' } }]);
    render(withQueries(<Usage />));
    expect((await screen.findByRole('alert')).textContent).toContain('Sign in to use this endpoint.');
  });
});

describe('authentication', () => {
  test('API calls carry the token; the health check does not', async () => {
    setTokenGetter(async () => 'tok.en.value');
    const calls = stubFetch(() => [200, { agents: [] }]);
    await api.agents();
    await api.health();
    expect((calls[0].init!.headers as Record<string, string>).Authorization).toBe('Bearer tok.en.value');
    expect((calls[1].init!.headers as Record<string, string>).Authorization).toBeUndefined();
  });

  test('the socket sends the token as a subprotocol, never in the address', () => {
    expect(socketUrl('exec_1')).toBe('ws://localhost:8000/api/executions/exec_1/ws');
    expect(socketProtocols('a.b.c')).toEqual(['agentvision.v1', 'bearer.a.b.c']);
    expect(socketProtocols(null)).toBeUndefined();
  });

  test('a session that cannot renew is reported as expired and nothing is sent', async () => {
    setTokenGetter(async () => {
      throw new Error('login_required');
    });
    const calls = stubFetch(() => [200, {}]);
    await expect(api.agents()).rejects.toMatchObject({ code: 'auth_expired' });
    expect(calls).toHaveLength(0);
  });

  test('a signed-in user gets an account menu with sign out', () => {
    stubFetch(() => [200, { status: 'ok' }]);
    const signOut = vi.fn();
    render(withQueries(<SessionContext.Provider value={{ user: { id: 'u', name: 'Test User' }, signOut }}><Shell>page</Shell></SessionContext.Provider>));
    fireEvent.click(screen.getByRole('button', { name: 'Sign out', hidden: true }));
    expect(signOut).toHaveBeenCalled();
    const nav = screen.getByRole('navigation', { name: 'Main' });
    expect(within(nav).getAllByRole('link')).toHaveLength(12);
  });

  test('the navigation opens and closes on small screens', () => {
    stubFetch(() => [200, { status: 'ok' }]);
    render(withQueries(<Shell>page</Shell>));
    fireEvent.click(screen.getByRole('button', { name: 'Open navigation' }));
    fireEvent.click(screen.getByRole('button', { name: 'Close navigation' }));
    expect(screen.queryByRole('button', { name: 'Close navigation' })).toBeNull();
  });
});

describe('execution history', () => {
  const live = [{ execution_id: 'exec_a', workflow: 'agents' as const, query: 'Compare TLS', status: 'completed' as const, created_at: '2026-12-05T10:00:00+00:00', duration_ms: 2000, agents: ['writing' as const], category: null, usage: null, error: null, source: 'api' }];
  const recorded = [
    { execution_id: 'exec_a', conversation_id: null, workflow: 'agents', status: 'completed', category: null, agents: ['writing'], duration_ms: 2000, started_at: '2026-12-05T10:00:00+00:00', input_tokens: 1, output_tokens: 1, total_tokens: 2, model_calls: 2, calls_without_usage: 1 },
    { execution_id: 'exec_old', conversation_id: null, workflow: 'chat', status: 'failed', category: null, agents: [], duration_ms: null, started_at: '2026-12-04T10:00:00+00:00', input_tokens: null, output_tokens: null, total_tokens: null, model_calls: 1, calls_without_usage: 1 },
  ];
  const rows = mergeExecutions(live, recorded);

  test('merges live and recorded runs without duplicates, keeping unknowns unknown', () => {
    expect(rows.map((r) => [r.id, r.hasTrace, r.tokens, r.query])).toEqual([['exec_a', true, null, 'Compare TLS'], ['exec_old', false, null, null]]);
  });

  test('filters, searches and sorts with unknown values last', () => {
    expect(filterExecutions(rows, 'failed', '', 'startedAt', false).map((r) => r.id)).toEqual(['exec_old']);
    expect(filterExecutions(rows, 'all', 'tls', 'startedAt', false).map((r) => r.id)).toEqual(['exec_a']);
    expect(filterExecutions(rows, 'all', '', 'durationMs', true).map((r) => r.id)).toEqual(['exec_a', 'exec_old']);
  });

  test('summaries use only known values', () => {
    expect(averageDuration(rows)).toEqual({ ms: 2000, count: 1 });
    expect(outcomesByDay(rows).map((d) => [d.completed, d.failed])).toEqual([[0, 1], [1, 0]]);
  });
});
