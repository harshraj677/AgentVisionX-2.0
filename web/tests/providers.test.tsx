// Provider settings screen. MOCKED: the backend is a stub; no AI provider is contacted.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, test, vi } from 'vitest';

import { ProviderSettings } from '~/components/provider-settings';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const provider = (name: string, label: string, extra: object = {}) => ({
  name, label, configured: true, enabled: false, key_variable: `${name.toUpperCase()}_API_KEY`, model: `${name}-model`, models: [`${name}-model`], role: 'none',
  available: false, unavailable_reason: 'switched off', verified_at: null, last_success_at: null, average_latency_ms: null, requests: 0, failures: 0, backup_calls: 0,
  input_tokens: null, output_tokens: null, total_tokens: null, calls_without_usage: 0, estimated_cost: null, calls_without_cost: 0, recent_errors: [], recent_fallbacks: [], ...extra,
});
const data = (can_edit = true) => ({
  providers: [provider('gemini', 'Google Gemini', { enabled: true, available: true, unavailable_reason: null, role: 'primary' }), provider('deepseek', 'DeepSeek'), provider('openai', 'OpenAI', { configured: false })],
  config: { priority: [], enabled: {}, models: {}, max_retries: null, agents: {} },
  agents: [{ agent_id: 'search', name: 'Search Agent', uses_model: false, can_disable: true, policy: null }, { agent_id: 'writing', name: 'Writing Agent', uses_model: true, can_disable: false, policy: null }],
  priority: ['gemini'], can_edit, your_user_id: can_edit ? null : 'auth0|abc', fallback_mode: 'on',
});

function mount(reply: (path: string, init?: RequestInit) => [number, unknown]) {
  const calls: { path: string; init?: RequestInit }[] = [];
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    const path = new URL(url).pathname;
    calls.push({ path, init });
    const [status, body] = reply(path, init);
    return { ok: status < 400, status, json: async () => body };
  });
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><ProviderSettings /></QueryClientProvider>);
  return calls;
}
const row = (name: string) => within(screen.getByRole('listitem', { name }));

describe('provider settings', () => {
  test('shows status and unavailable figures, tests a connection, reorders and saves', async () => {
    const calls = mount((path) => (path.endsWith('/test') ? [200, { provider: 'deepseek', model: 'deepseek-model', ok: false, latency_ms: null, code: 'provider_auth_error', message: 'The key was rejected.' }] : [200, data()]));
    await screen.findByRole('listitem', { name: 'Google Gemini' });
    expect(row('Google Gemini').getByText('Primary')).toBeTruthy();
    expect(row('OpenAI').getByText(/set OPENAI_API_KEY on the server/)).toBeTruthy();
    expect(row('DeepSeek').getByText('Unavailable / Unavailable / Unavailable')).toBeTruthy(); // never zero
    fireEvent.click(screen.getByRole('button', { name: 'Test DeepSeek' }));
    expect(await screen.findByText('Test failed (provider auth error): The key was rejected.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Raise the priority of DeepSeek' }));
    fireEvent.change(screen.getByLabelText('Writing Agent backup provider'), { target: { value: 'deepseek' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save provider settings' }));
    await waitFor(() => expect(calls.some((c) => c.init?.method === 'PUT')).toBe(true));
    const sent = JSON.parse(calls.find((c) => c.init?.method === 'PUT')!.init!.body as string);
    expect(sent.priority).toEqual(['deepseek', 'gemini', 'openai']);
    expect(sent.agents.writing).toMatchObject({ enabled: true, backup_provider: 'deepseek' });
  });

  test("the server's refusal is shown and the edit is kept", async () => {
    mount((_, init) => (init?.method === 'PUT' ? [422, { error: { code: 'provider_not_verified', message: 'Run a successful connection test first.' } }] : [200, data()]));
    await screen.findByRole('listitem', { name: 'DeepSeek' });
    fireEvent.click(row('DeepSeek').getByRole('checkbox', { name: 'Use this provider' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save provider settings' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Run a successful connection test first.');
    expect(screen.getByRole('button', { name: 'Save provider settings' })).toBeTruthy();
  });

  test('without administrator rights everything is read only', async () => {
    mount(() => [200, data(false)]);
    await screen.findByRole('listitem', { name: 'Google Gemini' });
    expect(screen.getByText(/add auth0\|abc to PROVIDER_ADMINS/)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Test Google Gemini' }) as HTMLButtonElement).disabled).toBe(true);
    expect((row('DeepSeek').getByRole('checkbox', { name: 'Use this provider' }) as HTMLInputElement).disabled).toBe(true);
  });
});
