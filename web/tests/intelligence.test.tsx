// Execution intelligence panel. SIMULATED: stub fetch and a fake WebSocket carrying a recording of the real
// orchestrator (with a fake AI model). Layout and sizes are not measured here; that needs a browser.
import { readFileSync } from 'node:fs';
import path from 'node:path';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, test, vi } from 'vitest';

import type { ExecutionLog, ExecutionSnapshot } from '@/types/execution';

import ChatPage from '~/app/chat/page';
import { Markdown } from '~/components/markdown';
import { ChatProvider } from '~/lib/chat';
import { filterLogs, savingsOf, severity, suggestions, type Metrics } from '~/lib/intelligence';

vi.mock('next/navigation', () => ({ usePathname: () => '/chat', useParams: () => ({}) }));

const recording = JSON.parse(readFileSync(path.resolve(__dirname, '../../mobile/tests/fixtures/execution-agents-success.json'), 'utf8'));
const done = recording.final as ExecutionSnapshot;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const metrics = (extra: Partial<Metrics> = {}): Metrics => ({
  execution_id: done.execution_id,
  currency: 'USD',
  totals: { model_calls: 3, input_tokens: 900, output_tokens: 100, total_tokens: 1000, estimated_cost: 0.004, priced_calls: 3, calls_without_usage: 0, calls_without_price: 0 },
  actual_cost: 0.004,
  by_agent: [
    { key: 'writing', model_calls: 2, input_tokens: 700, output_tokens: 80, total_tokens: 780, estimated_cost: 0.003, priced_calls: 2, calls_without_usage: 0, calls_without_price: 0 },
    { key: 'router', model_calls: 1, input_tokens: 200, output_tokens: 20, total_tokens: 220, estimated_cost: 0.001, priced_calls: 1, calls_without_usage: 0, calls_without_price: 0 },
  ],
  by_model: [],
  calls: [{ ts: '2026-12-10T10:00:00Z', agent: 'writing', provider: 'gemini', model: 'm', input_tokens: null, output_tokens: null, total_tokens: null, outcome: 'rate_limited', latency_ms: 5, retry: 0, fallback_reason: null, cost: null }],
  models: [{ provider: 'gemini', model: 'm', input_per_mtok: 1, output_per_mtok: 2, price_note: 'test', context_window: 1000, largest_input_tokens: 600 }],
  alternatives: [{ agent: 'writing', from_model: 'gemini/m', to_model: 'gemini/small', current_cost: 0.003, alternative_cost: 0.002, saving: 0.001 }],
  budgets: [],
  ...extra,
});

describe('log severities and suggestions', () => {
  const log = (level: ExecutionLog['level'], kind?: ExecutionLog['kind'], node_id: string | null = null): ExecutionLog => ({ id: 1, timestamp: '', execution_id: 'x', node_id, level, message: 'm', kind });

  test('severity follows the server level first, then the kind', () => {
    expect([log('ERROR', 'success'), log('WARNING', 'model'), log('INFO', 'step'), log('INFO', 'tool'), log('INFO', 'model'), log('INFO', 'success'), log('INFO')].map(severity)).toEqual(['ERROR', 'WARNING', 'STEP', 'STEP', 'MODEL', 'SUCCESS', 'INFO']);
  });

  test('the error filter includes warnings, and a step narrows the lines', () => {
    const logs = [log('ERROR'), log('WARNING', 'model', 'a'), log('INFO', 'step', 'a')];
    expect(filterLogs(logs, 'error', null)).toHaveLength(2);
    expect(filterLogs(logs, 'all', 'a')).toHaveLength(2);
    expect(filterLogs(logs, 'process', 'a')).toHaveLength(1);
  });

  test('suggestions come from this run and savings are the sum of the server alternatives', () => {
    const titles = suggestions(done, metrics()).map((s) => s.title).join(' | ');
    expect(titles).toContain('Writing Agent');
    expect(titles).toContain('1 model call(s) failed');
    expect(titles).toContain('Input is 90% of the tokens');
    expect(titles).toContain('over half of its context window');
    expect(savingsOf(metrics())).toEqual({ amount: 0.001, percent: 25 });
    expect(savingsOf(metrics({ alternatives: [] }))).toBeNull();
  });
});

class FakeSocket {
  static last: FakeSocket;
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: ((e: { code: number }) => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  constructor() {
    FakeSocket.last = this;
    setTimeout(() => this.onopen?.());
  }
  send() {}
  close() {
    this.closed = true;
  }
  push(message: unknown) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
}

const first = recording.messages[0].snapshot as ExecutionSnapshot;
const events = recording.messages.filter((m: { type: string }) => m.type === 'event');

const open = async () => {
  vi.stubGlobal('WebSocket', FakeSocket);
  vi.stubGlobal('fetch', async (url: string) => {
    const p = new URL(url).pathname;
    const body = p.endsWith('/metrics') ? metrics() : p === '/api/providers' ? { providers: [], agents: [] } : first;
    return { ok: true, status: 200, json: async () => body };
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ChatProvider userId="intelligence">
        <ChatPage />
      </ChatProvider>
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'Compare TLS' } });
  fireEvent.click(screen.getByRole('button', { name: 'Send' }));
  const panel = await screen.findByRole('region', { name: 'Execution intelligence' });
  await waitFor(() => expect(FakeSocket.last?.onmessage).toBeTruthy());
  act(() => FakeSocket.last.push({ type: 'snapshot', snapshot: first }));
  return panel;
};
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));

describe('execution intelligence panel', () => {
  test('minimizing keeps the stream, tab and filters; restore and maximize bring them back', async () => {
    const panel = await open();
    expect(screen.getAllByRole('tab')).toHaveLength(6);
    expect(panel.dataset.mode).toBe('normal');
    click('All');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show timestamps' }));

    click('Minimize panel');
    expect(panel.dataset.mode).toBe('min');
    expect(screen.queryByRole('tab')).toBeNull();
    // The execution carries on: events keep arriving while the panel is collapsed.
    act(() => events.forEach((m: unknown) => FakeSocket.last.push(m)));
    expect(screen.getByTestId('latest-log').textContent).toContain(done.logs.at(-1)!.message);
    await waitFor(() => expect(document.querySelector('article')).toBeTruthy());

    click('Restore panel');
    expect(panel.dataset.mode).toBe('normal');
    expect((screen.getByRole('checkbox', { name: 'Show timestamps' }) as HTMLInputElement).checked).toBe(false);
    expect(within(screen.getByTestId('log-list')).getAllByRole('listitem')).toHaveLength(done.logs.length);

    fireEvent.click(screen.getByRole('tab', { name: 'Sources' }));
    click('Maximize panel');
    expect(panel.dataset.mode).toBe('max');
    expect(screen.getByTestId('conversation').hidden).toBe(true);
    expect(screen.getByLabelText('Message')).toBeTruthy(); // the composer is never covered
    expect(screen.getByRole('tab', { name: 'Sources' }).getAttribute('aria-selected')).toBe('true');
    click('Restore panel');
    expect(screen.getByTestId('conversation').hidden).toBe(false);
  });

  test('pause holds the view while new lines arrive, resume shows them', async () => {
    await open();
    const lines = () => within(screen.getByTestId('log-list')).queryAllByRole('listitem').length;
    const before = lines();
    click('Pause viewing');
    act(() => events.forEach((m: unknown) => FakeSocket.last.push(m)));
    expect(lines()).toBe(before);
    expect(screen.getByText(/new line\(s\) since paused/)).toBeTruthy();
    click('Resume viewing');
    expect(lines()).toBe(done.logs.length);
  });

  test('each tab shows only its own content, from the server figures', async () => {
    await open();
    act(() => events.forEach((m: unknown) => FakeSocket.last.push(m)));
    const tab = (name: string) => fireEvent.click(screen.getByRole('tab', { name }));
    tab('Token & Cost Analysis');
    expect(await screen.findByText('By agent')).toBeTruthy();
    expect(screen.getByText('Prices and context')).toBeTruthy();
    expect(screen.queryByText('Errors and warnings')).toBeNull();
    tab('Execution Details');
    expect(screen.getByText('Errors and warnings')).toBeTruthy();
    expect(screen.queryByText('Prices and context')).toBeNull();
    tab('Model & Provider');
    expect(screen.getByText('Fallback history (this execution)')).toBeTruthy();
    tab('Optimization');
    expect(screen.getByText(/not guaranteed savings/)).toBeTruthy();
    expect(screen.getByText('gemini/small')).toBeTruthy();
    tab('Sources');
    expect(screen.getByText('Web search results (Tavily)')).toBeTruthy();
    // the summary row shows the costs the server computed
    expect(screen.getByText('Estimated cost')).toBeTruthy();
    expect(screen.getByText('Actual cost')).toBeTruthy();
  });
});

describe('code blocks', () => {
  test('show their language and copy exactly the code', async () => {
    const writeText = vi.fn(async () => {});
    Object.assign(navigator, { clipboard: { writeText } });
    render(<Markdown>{'```python\nprint("hi")\n```'}</Markdown>);
    expect(screen.getByText('python')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Copy code' }));
    expect(writeText).toHaveBeenCalledWith('print("hi")\n');
  });
});
