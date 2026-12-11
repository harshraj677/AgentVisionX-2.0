// Redaction control, document-instruction warning and incomplete-budget wording. MOCKED: the backend is a stub fetch.
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, test, vi } from 'vitest';

import ChatPage from '~/app/chat/page';
import { CostView } from '~/components/cost';
import { Reply } from '~/components/run';
import { ChatProvider } from '~/lib/chat';
import type { CostReport } from '~/lib/lab';

vi.mock('next/navigation', () => ({ usePathname: () => '/', useParams: () => ({}) }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

const SECRET = 'Write to meera.nair@example.org about the delay.';
const CLEANED = 'Write to [EMAIL_ADDRESS] about the delay.';
const refusal = [403, { error: { code: 'privacy_redaction_required', message: 'This message must be redacted.' } }] as const;

const stub = (canProceed = true) => {
  const calls: { url: string; body: any }[] = [];
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    calls.push({ url, body: init?.body ? JSON.parse(init.body as string) : null });
    const [status, body] = url.endsWith('/api/privacy/redact') ? [200, { redacted_text: CLEANED, scan: { can_proceed: canProceed } }] : refusal;
    return { ok: status < 400, status, json: async () => body };
  });
  return calls;
};

const send = () => {
  render(<ChatProvider userId="redact"><ChatPage /></ChatProvider>);
  fireEvent.change(screen.getByLabelText('Message'), { target: { value: SECRET } });
  fireEvent.click(screen.getByRole('button', { name: 'Send' }));
};

describe('redaction control', () => {
  test('shows the redacted text first, sends only that, and removes the original from this browser', async () => {
    const calls = stub();
    send();
    fireEvent.click(await screen.findByRole('button', { name: 'Redact' }));
    await screen.findByRole('button', { name: 'Send redacted' });
    expect(screen.getByRole('alertdialog').textContent).toContain(CLEANED);
    expect(calls.filter((c) => c.url.endsWith('/api/executions'))).toHaveLength(1); // nothing sent by asking to redact
    fireEvent.click(screen.getByRole('button', { name: 'Send redacted' }));
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith('/api/executions'))).toHaveLength(2));
    const second = calls.filter((c) => c.url.endsWith('/api/executions'))[1].body.agents;
    expect(second).toMatchObject({ query: CLEANED, privacy_ack: false });
    expect(JSON.stringify(second)).not.toContain('meera');
    expect(localStorage.getItem('agentvision.web.conversations.redact')).not.toContain('meera');
  });

  test('says so when redaction cannot make the message sendable', async () => {
    stub(false);
    send();
    fireEvent.click(await screen.findByRole('button', { name: 'Redact' }));
    expect((await screen.findByRole('alert')).textContent).toContain('could not be redacted');
    expect(screen.queryByRole('button', { name: 'Send redacted' })).toBeNull();
  });
});

test('a document answer warns which page had instruction-like text', () => {
  const passage = (page: number, flags: string[]) => ({ ref: `D${page}`, document_id: 'd', filename: 'policy.pdf', page_number: page, extraction_method: 'native' as const, excerpt: '', flags, cited: false });
  render(<Reply message={{ id: 'm', role: 'assistant', content: 'ok', createdAt: 0, passages: [passage(1, []), passage(2, ['possible_prompt_injection'])] }} />);
  const warning = screen.getByRole('alert').textContent;
  expect(warning).toContain('policy.pdf (page 2)');
  expect(warning).not.toContain('page 1');
});

test('a budget with unpriced calls is reported as unconfirmed, with the priced part', () => {
  const figures = { model_calls: 2, input_tokens: 10, output_tokens: 5, total_tokens: 15, estimated_cost: 0.5, priced_calls: 1, calls_without_usage: 0, calls_without_price: 1 };
  const report: CostReport = {
    currency: 'USD', totals: figures, by_model: [], by_provider: [], by_agent: [], by_workflow: [], by_execution: [], trend: [], prices: [], unpriced_models: [],
    budgets: [{ period: 'month', amount: 5, warn_percent: 80, spent: 0.5, unpriced_calls: 1, percent: 10, state: 'unknown' }], tracking_since: null,
  };
  render(<CostView report={report} bucket="day" onBucket={() => {}} onSaved={() => {}} />);
  expect(screen.getByRole('alert').textContent).toContain('cannot be confirmed');
});
