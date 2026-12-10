'use client';
/** Settings: which AI providers answer, in what order, and per-agent overrides. Everything shown comes from the server;
 *  a figure the provider did not report is shown as unavailable, never as zero. */
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowDown, ArrowUp } from 'lucide-react';
import { useState } from 'react';

import { providersApi, type AgentPolicy, type ProviderConfig, type ProviderInfo, type ProviderName, type ProvidersData, type ProviderTest } from '~/lib/providers';

import { Button, ErrorNote, Field, Panel, Skeleton } from './ui';

const NO_POLICY: AgentPolicy = { enabled: true, primary_provider: null, primary_model: null, backup_provider: null, backup_model: null, timeout_seconds: null, max_retries: null, max_output_tokens: null };
const input = 'min-w-0 rounded-md border border-line bg-panel px-2 py-1 text-sm disabled:opacity-50';
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : 'Never');
const count = (n: number | null) => (n == null ? 'Unavailable' : n.toLocaleString());
const words = (code: string) => code.replace(/_/g, ' ');

function statusOf(p: ProviderInfo): string {
  if (!p.configured) return `Not configured: set ${p.key_variable} on the server and restart it`;
  if (!p.enabled) return 'Switched off';
  return p.available ? 'Available' : `Unavailable: ${p.unavailable_reason ?? 'unknown reason'}`;
}

export function ProviderSettings() {
  const client = useQueryClient();
  const query = useQuery({ queryKey: ['providers'], queryFn: providersApi.list });
  /** Unsaved edits; null while there are none. */
  const [draft, setDraft] = useState<ProviderConfig | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [saving, setSaving] = useState(false);
  const [tests, setTests] = useState<Partial<Record<ProviderName, ProviderTest | 'running'>>>({});

  if (query.isPending) {
    return (
      <Panel title="AI providers">
        <Skeleton />
      </Panel>
    );
  }
  if (query.error || !query.data?.providers) {
    return (
      <Panel title="AI providers">
        <div className="p-3">
          <ErrorNote error={query.error ?? 'The server did not describe its providers.'} onRetry={() => void query.refetch()} />
        </div>
      </Panel>
    );
  }

  const data: ProvidersData = query.data;
  const config = draft ?? data.config;
  const names = data.providers.map((p) => p.name);
  const order = [...config.priority.filter((n) => names.includes(n)), ...names.filter((n) => !config.priority.includes(n))];
  const locked = !data.can_edit || saving;
  const edit = (change: Partial<ProviderConfig>) => setDraft({ ...config, ...change });
  const label = (name: ProviderName) => data.providers.find((p) => p.name === name)?.label ?? name;

  const move = (name: ProviderName, by: number) => {
    const next = [...order];
    const from = next.indexOf(name);
    [next[from], next[from + by]] = [next[from + by], next[from]];
    edit({ priority: next });
  };

  async function save() {
    setSaving(true);
    setError(null);
    try {
      client.setQueryData(['providers'], await providersApi.save(config));
      setDraft(null);
    } catch (e) {
      setError(e);
    } finally {
      setSaving(false);
    }
  }

  async function test(name: ProviderName) {
    setError(null);
    setTests((t) => ({ ...t, [name]: 'running' }));
    try {
      const result = await providersApi.test(name);
      setTests((t) => ({ ...t, [name]: result }));
      await query.refetch();
    } catch (e) {
      setTests((t) => ({ ...t, [name]: undefined }));
      setError(e);
    }
  }

  return (
    <>
      <Panel title="AI providers">
        <p className="border-b border-line px-4 py-2 text-xs text-muted">
          The first available provider answers; the next ones are backups for outages, rate limits and timeouts. Sign-in
          errors, rejected requests and refusals are reported, not passed to another provider. API keys are set on the
          server and are never shown here.
        </p>
        {!data.can_edit ? (
          <p className="border-b border-line px-4 py-2 text-xs text-warn">
            Only an administrator can change these settings.{data.your_user_id ? ` To become one, add ${data.your_user_id} to PROVIDER_ADMINS on the server.` : ''}
          </p>
        ) : null}
        <ol className="divide-y divide-line">
          {order.map((name, index) => {
            const p = data.providers.find((x) => x.name === name)!;
            const result = tests[name];
            const enabled = config.enabled[name] ?? p.enabled;
            return (
              <li key={name} aria-label={p.label} className="space-y-2 px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold">{p.label}</span>
                  {p.role !== 'none' ? <span className="rounded-full bg-accent-soft px-2 py-0.5 text-xs font-medium text-accent">{p.role === 'primary' ? 'Primary' : 'Backup'}</span> : null}
                  <span className={`text-xs ${p.available && p.enabled ? 'text-ok' : 'text-muted'}`}>{statusOf(p)}</span>
                  <span className="ml-auto flex gap-1">
                    <Button variant="ghost" aria-label={`Raise the priority of ${p.label}`} disabled={locked || index === 0} onClick={() => move(name, -1)}>
                      <ArrowUp className="size-4" />
                    </Button>
                    <Button variant="ghost" aria-label={`Lower the priority of ${p.label}`} disabled={locked || index === order.length - 1} onClick={() => move(name, 1)}>
                      <ArrowDown className="size-4" />
                    </Button>
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-3 text-sm">
                  <label className="flex items-center gap-1.5">
                    <input type="checkbox" checked={enabled} disabled={locked || (!p.configured && !enabled)} onChange={(e) => edit({ enabled: { ...config.enabled, [name]: e.target.checked } })} />
                    Use this provider
                  </label>
                  <label className="flex min-w-0 items-center gap-1.5">
                    Model
                    <input className={input} aria-label={`${p.label} model`} list={`models-${name}`} value={config.models[name] ?? p.model ?? ''} disabled={locked} onChange={(e) => edit({ models: { ...config.models, [name]: e.target.value } })} />
                    <datalist id={`models-${name}`}>
                      {p.models.map((m) => (
                        <option key={m} value={m} />
                      ))}
                    </datalist>
                  </label>
                  <Button disabled={locked || !p.configured || draft !== null || result === 'running'} aria-label={`Test ${p.label}`} onClick={() => void test(name)}>
                    {result === 'running' ? 'Testing…' : 'Test connection'}
                  </Button>
                </div>
                {result && result !== 'running' ? (
                  <p role="status" className={`text-sm ${result.ok ? 'text-ok' : 'text-bad'}`}>
                    {result.ok ? `Connected: ${result.model} answered in ${result.latency_ms} ms.` : `Test failed (${words(result.code ?? 'error')}): ${result.message}`}
                  </p>
                ) : null}
                <details>
                  <summary className="cursor-pointer text-xs text-muted">
                    {p.requests} request(s), {p.failures} failed. Details
                  </summary>
                  <dl className="mt-1 divide-y divide-line text-sm">
                    <Field label="Connection test">{p.verified_at ? `Passed ${when(p.verified_at)}` : 'Not tested'}</Field>
                    <Field label="Last success">{when(p.last_success_at)}</Field>
                    <Field label="Average latency">{p.average_latency_ms == null ? 'Unavailable' : `${Math.round(p.average_latency_ms)} ms`}</Field>
                    <Field label="Used as backup">{p.backup_calls}</Field>
                    <Field label="Tokens (in / out / total)">{`${count(p.input_tokens)} / ${count(p.output_tokens)} / ${count(p.total_tokens)}`}</Field>
                    {p.calls_without_usage ? <Field label="Calls without reported usage">{p.calls_without_usage}</Field> : null}
                    <Field label="Estimated cost">
                      {p.estimated_cost == null ? 'Unavailable (no price configured or no usage)' : `$${p.estimated_cost}${p.calls_without_cost ? `, excluding ${p.calls_without_cost} call(s)` : ''}`}
                    </Field>
                  </dl>
                  {p.recent_errors.length ? (
                    <ul className="mt-1 text-xs text-bad">
                      {p.recent_errors.map((e, i) => (
                        <li key={i}>
                          {when(e.ts)}: {e.model}: {words(e.code)}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  {p.recent_fallbacks.length ? (
                    <ul className="mt-1 text-xs text-muted">
                      {p.recent_fallbacks.map((f, i) => (
                        <li key={i}>
                          {when(f.ts)}: answered as backup{f.agent ? ` for ${f.agent}` : ''} ({words(f.reason)})
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </details>
              </li>
            );
          })}
        </ol>
      </Panel>

      <Panel title="Agent models">
        <p className="border-b border-line px-4 py-2 text-xs text-muted">
          Leave a field empty to use the provider order above. The Search Agent uses Tavily, not a language model.
        </p>
        <div className="divide-y divide-line">
          {data.agents.map((agent) => {
            const policy = config.agents[agent.agent_id] ?? NO_POLICY;
            const set = (change: Partial<AgentPolicy>) => edit({ agents: { ...config.agents, [agent.agent_id]: { ...policy, ...change } } });
            const pick = (key: 'primary_provider' | 'backup_provider', text: string) => (
              <label className="flex items-center gap-1.5">
                {text}
                <select className={input} aria-label={`${agent.name} ${text.toLowerCase()} provider`} value={policy[key] ?? ''} disabled={locked} onChange={(e) => set({ [key]: (e.target.value || null) as ProviderName | null })}>
                  <option value="">Automatic</option>
                  {names.map((n) => (
                    <option key={n} value={n}>
                      {label(n)}
                    </option>
                  ))}
                </select>
              </label>
            );
            const model = (key: 'primary_model' | 'backup_model', text: string) => (
              <input className={input} aria-label={`${agent.name} ${text}`} placeholder={text} value={policy[key] ?? ''} disabled={locked} onChange={(e) => set({ [key]: e.target.value.trim() || null })} />
            );
            const number = (key: 'timeout_seconds' | 'max_retries' | 'max_output_tokens', text: string, min: number, max: number) => (
              <label className="flex items-center gap-1.5">
                {text}
                <input type="number" className={`${input} w-24`} aria-label={`${agent.name} ${text.toLowerCase()}`} min={min} max={max} value={policy[key] ?? ''} disabled={locked} onChange={(e) => set({ [key]: e.target.value === '' ? null : Number(e.target.value) })} />
              </label>
            );
            return (
              <details key={agent.agent_id} className="px-4 py-2">
                <summary className="cursor-pointer text-sm font-medium">
                  {agent.name}
                  <span className="ml-2 font-normal text-muted">{!policy.enabled ? 'Off' : policy.primary_provider ? label(policy.primary_provider) : agent.uses_model ? 'Automatic' : 'Tavily'}</span>
                </summary>
                <div className="space-y-2 py-2 text-sm">
                  <label className="flex items-center gap-1.5">
                    <input type="checkbox" checked={policy.enabled} disabled={locked || !agent.can_disable} onChange={(e) => set({ enabled: e.target.checked })} />
                    Enabled
                  </label>
                  {agent.uses_model ? (
                    <>
                      <div className="flex flex-wrap items-center gap-2">
                        {pick('primary_provider', 'Primary')}
                        {model('primary_model', 'primary model')}
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        {pick('backup_provider', 'Backup')}
                        {model('backup_model', 'backup model')}
                      </div>
                      <div className="flex flex-wrap items-center gap-3">
                        {number('timeout_seconds', 'Timeout (s)', 5, 300)}
                        {number('max_retries', 'Retries', 0, 3)}
                        {number('max_output_tokens', 'Max tokens', 256, 128000)}
                      </div>
                    </>
                  ) : null}
                </div>
              </details>
            );
          })}
        </div>
      </Panel>

      {error ? <ErrorNote error={error} /> : null}
      {draft ? (
        <div className="flex items-center gap-2">
          <Button variant="primary" disabled={locked} onClick={() => void save()}>
            {saving ? 'Saving…' : 'Save provider settings'}
          </Button>
          <Button disabled={saving} onClick={() => (setDraft(null), setError(null))}>
            Discard changes
          </Button>
          <span className="text-xs text-muted">Test connection is available after saving.</span>
        </div>
      ) : null}
    </>
  );
}
