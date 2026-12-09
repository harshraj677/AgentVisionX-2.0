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
import { ExecutionPanel } from '~/components/execution-panel';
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
    for (const heading of ['Input', 'Output', 'Related sources', 'Logs']) expect(screen.getByRole('heading', { name: heading })).toBeTruthy();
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

describe('execution panel in chat', () => {
  const answer = (snapshot: unknown) => (url: string): [number, unknown] => {
    const p = new URL(url).pathname;
    if (p.endsWith('/events')) return [200, { events: [{ event_id: 'e1', seq: 1, execution_id: 'x', event_type: 'node.started', timestamp: '2026-12-05T10:00:00+00:00', node_id: 'agent_search', agent_id: 'search', status: 'running', data: {} }], last_seq: 1 }];
    if (p.endsWith('/usage/executions')) return [200, { executions: [{ execution_id: done.execution_id, model_calls: 7, calls_without_usage: 0 }], conversation_totals: null }];
    return [200, snapshot];
  };
  const panel = (props: Partial<React.ComponentProps<typeof ExecutionPanel>> = {}) =>
    render(withQueries(<ExecutionPanel executionId={done.execution_id} defaultOpen {...props} />));
  // The execution-level tabs come first; the selected step has its own Details/Input/Output/Logs/Events/Sources/Tokens tabs.
  const tab = (name: string) => fireEvent.click(screen.getAllByRole('tab', { name })[0]);

  test('shows the real graph, header facts and all seven tabs', async () => {
    stubFetch(answer(done));
    panel();
    expect(await screen.findByRole('tab', { name: 'Workflow' })).toBeTruthy();
    for (const name of ['Workflow', 'Response', 'Event Timeline', 'Logs', 'Sources', 'Input / Output', 'Tokens & Usage']) expect(screen.getAllByRole('tab', { name })[0]).toBeTruthy();
    expect(screen.getByText('Workflow Execution')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Writing Agent: completed' })).toBeTruthy();
    expect(screen.getByRole('link', { name: /Replay/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Export/ })).toBeTruthy();
  });

  test('response, timeline, logs, sources, input/output and usage tabs show server data', async () => {
    stubFetch(answer(done));
    panel();
    await screen.findByRole('tab', { name: 'Response' });
    tab('Response');
    expect(screen.queryByText('No response was produced')).toBeNull();
    tab('Event Timeline');
    expect(await screen.findByText('node.started')).toBeTruthy();
    tab('Logs');
    expect(screen.getByRole('button', { name: /Copy logs/ })).toBeTruthy();
    expect(screen.getByLabelText('Search logs')).toBeTruthy();
    tab('Sources');
    expect(screen.getAllByRole('link', { name: /Open source/ }).length + screen.queryAllByText(/No sources/).length).toBeGreaterThan(0);
    tab('Input / Output');
    expect(screen.getByText('Final output')).toBeTruthy();
    expect(screen.getByText('Step input')).toBeTruthy();
    tab('Tokens & Usage');
    expect(await screen.findByText('7')).toBeTruthy(); // model calls, from the usage record
    expect(screen.getByText('Per agent')).toBeTruthy();
    expect(screen.getByText('Per model')).toBeTruthy();
  });

  test('clicking each step replaces the step details and stays on the page', async () => {
    stubFetch(answer(done));
    panel();
    await screen.findByRole('tab', { name: 'Workflow' });
    for (const node of done.nodes) {
      fireEvent.click(screen.getByRole('button', { name: `${node.name}: ${node.status}` }));
      expect(screen.getByRole('heading', { name: node.name, level: 3 })).toBeTruthy();
      expect(screen.getAllByRole('heading', { level: 3 }).filter((h) => h.textContent !== 'Workflow')).toHaveLength(1);
      expect(screen.getByRole('button', { name: `${node.name}: ${node.status}` }).getAttribute('aria-pressed')).toBe('true');
    }
    fireEvent.click(screen.getByRole('button', { name: 'Writing Agent: completed' }));
    for (const name of ['Input', 'Output', 'Logs', 'Events', 'Sources', 'Tokens & Usage', 'Details']) fireEvent.click(screen.getAllByRole('tab', { name }).at(-1)!);
    expect(screen.getByRole('button', { name: /Export/ })).toBeTruthy();
  });

  test('a failed run still shows its errors in Logs', async () => {
    stubFetch(answer(failure.final));
    panel({ executionId: failure.final.execution_id });
    await screen.findAllByRole('tab', { name: 'Logs' });
    tab('Logs');
    expect(screen.getByRole('region', { name: 'Errors' }).textContent).toContain('research_auth_error');
    expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull();
  });

  test('a collapsed panel makes no request; an expired execution falls back to the saved summary', async () => {
    const calls = stubFetch(() => [404, { error: { code: 'execution_not_found', message: 'gone' } }]);
    const saved = { status: 'completed', selected: ['Writing Agent'], steps: [{ nodeId: 'agent_writing', agentId: 'writing', name: 'Writing Agent', status: 'completed', durationMs: 5, usage: null, unreported: 0, retries: 0, error: null }], durationMs: 5, usage: null } as unknown as Parameters<typeof ExecutionPanel>[0]['saved'];
    render(withQueries(<ExecutionPanel executionId="exec_old" saved={saved} />));
    expect(calls).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: /Workflow Execution/ }));
    expect(await screen.findByText('The full trace is no longer available.')).toBeTruthy();
    expect(screen.getByText('Writing Agent', { selector: 'li span' })).toBeTruthy();
  });

  test('two panels keep separate executions', async () => {
    stubFetch((url) => [200, url.includes('exec_a') ? { ...done, execution_id: 'exec_a' } : { ...failure.final, execution_id: 'exec_b' }]);
    render(withQueries(<><ExecutionPanel executionId="exec_a" defaultOpen /><ExecutionPanel executionId="exec_b" defaultOpen /></>));
    await waitFor(() => expect(screen.getAllByRole('region', { name: 'Workflow execution' })).toHaveLength(2));
    await waitFor(() => expect(screen.getAllByRole('tab', { name: 'Workflow' })).toHaveLength(2));
    const [a, b] = screen.getAllByRole('region', { name: 'Workflow execution' });
    expect(within(a).getByRole('button', { name: /Workflow Execution/ }).textContent).toContain('Completed');
    expect(within(b).getByRole('button', { name: /Workflow Execution/ }).textContent).toContain('Failed');
  });

  test('chat and step inspection are separate views; Back and Continue restore the same conversation', async () => {
    const calls = stubFetch(() => [200, done]);
    render(withQueries(<ChatProvider userId="panel"><ChatPage /></ChatProvider>));
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'Compare TLS' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await screen.findByRole('region', { name: 'Workflow execution' });
    const article = await waitFor(() => {
      const a = document.querySelector('article');
      expect(a).toBeTruthy();
      return a!;
    });
    expect(article.textContent).toContain(String((done.result as { response: string }).response).slice(0, 20));
    expect(JSON.parse(calls[0].init!.body as string).workflow).toBe('agents');
    // default: chat view, no inspection
    expect(screen.queryByTestId('step-inspection')).toBeNull();
    expect(screen.queryByRole('region', { name: 'Conversations' })).toBeNull(); // no history panel until History is opened
    // a step replaces chat, answer and composer
    fireEvent.click(screen.getByRole('button', { name: /Query Input/ }));
    expect(screen.getByTestId('step-inspection').textContent).toContain('Query Input');
    expect(screen.queryByTestId('conversation')).toBeNull();
    expect(document.querySelector('article')).toBeNull();
    expect((screen.getByTestId('composer') as HTMLElement).hidden).toBe(true);
    // the strip stays; another step switches in place
    fireEvent.click(screen.getByRole('button', { name: 'Writing Agent: completed' }));
    expect(screen.getAllByTestId('step-inspection')).toHaveLength(1);
    expect(screen.getByTestId('step-inspection').textContent).toContain('Writing Agent');
    // Back to Chat: same conversation, no new execution
    fireEvent.click(screen.getByRole('button', { name: /Back to Chat/ }));
    expect(screen.queryByTestId('step-inspection')).toBeNull();
    expect(document.querySelector('article')!.textContent).toContain(String((done.result as { response: string }).response).slice(0, 20));
    expect(calls.filter((c) => c.init?.method === 'POST')).toHaveLength(1);
    // Continue Chat: composer usable (focused) and the follow-up keeps the context
    fireEvent.click(screen.getByRole('button', { name: 'Writing Agent: completed' }));
    fireEvent.click(screen.getByRole('button', { name: /Continue Chat/ }));
    expect(document.activeElement).toBe(screen.getByLabelText('Message'));
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'And QUIC?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(calls.filter((c) => c.init?.method === 'POST')).toHaveLength(2));
    const second = JSON.parse(calls.filter((c) => c.init?.method === 'POST')[1].init!.body as string).agents;
    expect(second.query).toBe('And QUIC?');
    expect(second.history.map((m: { role: string }) => m.role)).toEqual(['user', 'assistant']);
    expect(screen.getByRole('button', { name: /Conversation history/ })).toBeTruthy();
  });

  test('regenerate asks the same question again', async () => {
    const calls = stubFetch(() => [200, done]);
    render(withQueries(<ChatProvider userId="regen"><ChatPage /></ChatProvider>));
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'Compare TLS' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    fireEvent.click(await screen.findByRole('button', { name: /Regenerate/ }));
    await waitFor(() => expect(calls.filter((c) => c.init?.method === 'POST')).toHaveLength(2));
    expect(JSON.parse(calls.filter((c) => c.init?.method === 'POST')[1].init!.body as string).agents.query).toBe('Compare TLS');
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
    expect(within(nav).getAllByRole('link')).toHaveLength(8);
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
