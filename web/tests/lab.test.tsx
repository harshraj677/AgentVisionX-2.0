// Playground, Agent Performance, Cost and Evaluation screens. MOCKED: the backend is a stub fetch with hand-written
// replies in the server's shape. No provider is called.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, test, vi } from 'vitest';

import Evaluations from '~/app/evaluations/page';
import { AgentPerformance as Performance } from '~/components/agent-performance';
import Playground from '~/app/playground/page';
import { CostView } from '~/components/cost';
import { diffLines, money, type CostReport } from '~/lib/lab';

vi.mock('next/navigation', () => ({ usePathname: () => '/', useParams: () => ({}) }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const wrap = (ui: React.ReactNode) => (
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>
);
const stub = (reply: (url: string, init?: RequestInit) => [number, unknown]) => {
  const calls: { url: string; method: string; body: any }[] = [];
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body ? JSON.parse(init.body as string) : null });
    const [status, body] = reply(url, init);
    return { ok: status < 400, status, json: async () => body };
  });
  return calls;
};

describe('helpers', () => {
  test('line differences and unknown money', () => {
    expect(diffLines('a\nb\nc', 'a\nx\nc').map((l) => `${l.kind}:${l.text}`)).toEqual(['same:a', 'removed:b', 'added:x', 'same:c']);
    expect(money(null)).toBe('Unavailable');
    expect(money(0)).not.toBe('Unavailable');
  });
});

describe('playground', () => {
  test('saves only after the user confirms a privacy warning, with the chosen agents', async () => {
    let posts = 0;
    const calls = stub((url, init) => {
      if (url.endsWith('/api/agents')) return [200, { agents: [] }];
      if (init?.method === 'POST') {
        posts++;
        if (posts === 1) return [409, { error: { code: 'privacy_confirmation_required', message: 'Confirm to send it.' } }];
        return [201, { id: 'pr_1', name: 'n', created_at: '', versions: [{ id: 'pv_1', version: 1, text: 'Explain TLS', config: {}, created_at: '' }] }];
      }
      return [200, { prompts: [] }];
    });
    render(wrap(<Playground />));
    fireEvent.change(screen.getByLabelText('Prompt text'), { target: { value: 'Explain TLS' } });
    fireEvent.change(screen.getByLabelText('Task type'), { target: { value: 'research' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save as new prompt' }));
    await screen.findByText('Confirm to send it.');
    fireEvent.click(screen.getByRole('button', { name: 'Continue anyway' }));
    await waitFor(() => expect(posts).toBe(2));
    const sent = calls.filter((c) => c.method === 'POST').map((c) => c.body);
    expect(sent.map((b) => b.privacy_ack)).toEqual([false, true]);
    expect(sent[1].config.agents).toEqual(['search', 'research', 'writing', 'quality']);
    expect(calls.some((c) => c.url.includes('/api/executions'))).toBe(false); // saving never runs anything
  });
});

describe('agent performance', () => {
  test('shows unknown figures as unavailable, never zero', async () => {
    stub(() => [200, {
      agents: [{ agent_id: 'search', name: 'Search Agent', runs: 0, completed: 0, failed: 0, cancelled: 0, success_rate: null, average_duration_ms: null, average_tokens: null, runs_with_tokens: 0, total_tokens: null, retries: 0, timeouts: 0, quality_revisions: null, failure_reasons: {} }],
      trend: [], executions: 0, truncated: false, categories: [], history_since: null, retention_days: 90,
    }]);
    render(wrap(<Performance />));
    const row = (await screen.findByText('Search Agent')).closest('tr')!;
    expect(within(row).getAllByText('Unavailable')).toHaveLength(2);
    expect(screen.getByText('No agent runs in this range')).toBeTruthy();
  });
});

describe('cost', () => {
  const figures = { model_calls: 3, input_tokens: 10, output_tokens: 5, total_tokens: 15, estimated_cost: null, priced_calls: 0, calls_without_usage: 1, calls_without_price: 2 };
  const report: CostReport = {
    currency: 'USD', totals: figures, by_model: [], by_provider: [], by_agent: [], by_workflow: [], by_execution: [], trend: [], prices: [],
    unpriced_models: ['gemini / m'], budgets: [{ period: 'month', amount: 5, warn_percent: 80, spent: null, unpriced_calls: 3, percent: null, state: 'unknown' }], tracking_since: null,
  };

  test('says what the estimate leaves out and does not invent a total', () => {
    render(<CostView report={report} bucket="day" onBucket={() => {}} onSaved={() => {}} />);
    expect(screen.getByText('Estimated cost').nextElementSibling!.textContent).toBe('Unavailable');
    expect(document.body.textContent).not.toContain('$0');
    expect(screen.getByText(/leaves out 1 calls that reported no usage and 2 calls with no price/)).toBeTruthy();
    expect(screen.getByRole('alert').textContent).toContain('cannot be checked');
    expect(screen.getByRole('button', { name: 'Add price' })).toHaveProperty('disabled', true);
  });
});

describe('evaluations', () => {
  test('starting a run needs a second, informed confirmation', async () => {
    const calls = stub((url, init) => {
      if (init?.method === 'POST') return [429, { error: { code: 'x', message: 'no' } }];
      if (url.includes('/runs')) return [200, { runs: [] }];
      return [200, { datasets: [{ id: 'ds_1', name: 'Basics', created_at: '', cases: [{ question: 'q', expected: '', must_include: [] }] }] }];
    });
    render(wrap(<Evaluations />));
    fireEvent.click(await screen.findByRole('button', { name: 'Run evaluation' }));
    expect(screen.getByText(/real provider calls/)).toBeTruthy();
    expect(calls.some((c) => c.method === 'POST')).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Confirm: run 1 questions' }));
    await waitFor(() => expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1));
  });
});
