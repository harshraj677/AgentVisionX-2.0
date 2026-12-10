'use client';
/** The execution panel: one workflow run (header, graph, step details and seven inspection tabs). It is embedded in
 *  every assistant message in Chat and also drives the standalone trace page. All data is the server snapshot
 *  from `useLiveExecution` (WebSocket with sequence recovery, reconnect and polling fallback); nothing is invented, and
 *  anything the server did not report is shown as "Unavailable". */
import { useQuery } from '@tanstack/react-query';
import { Calendar, Check, ChevronDown, ChevronRight, Clock, Coins, Copy, Download, Ellipsis, ExternalLink, History, Network, X } from 'lucide-react';
import Link from 'next/link';
import { useMemo, useState } from 'react';

import { AGENT_NAMES, agentDetail } from '@/services/agentView';
import { formatPayload } from '@/services/executionState';
import { usageLine, type RunRecord } from '@/services/runRecord';
import type { AgentId, AgentRunResult, AgentSource } from '@/types/agents';
import type { ExecutionEvent, ExecutionNode, ExecutionSnapshot } from '@/types/execution';

import { api } from '~/lib/api';
import { formatDateTime, formatDuration, formatTime, shortId, titleCase } from '~/lib/format';
import { useLiveExecution } from '~/lib/live';

import { WorkflowGraph } from './graph';
import { WorkflowSteps } from './workflow-steps';
import { Markdown, Sources } from './markdown';
import { Button, Code, Empty, ErrorNote, Field, Skeleton, Status, Tabs } from './ui';

const UNAVAILABLE = 'Unavailable';
const list = (v: unknown): string[] => (Array.isArray(v) ? v.map(String) : []);
const known = (v: number | null | undefined) => (v == null ? UNAVAILABLE : String(v));
/** The provider a step reported, or the prefix of its model id ("gemini/gemini-2.5-flash"), which names it. */
const providerOf = (output: Record<string, unknown> | null | undefined): string | null => {
  if (typeof output?.provider === 'string') return output.provider;
  const first = list(output?.models)[0];
  return first?.includes('/') ? first.split('/')[0] : null;
};
const time = (iso: string | null | undefined) => (iso ? formatTime(iso) : UNAVAILABLE);

/** Whether each panel is open survives the live → saved switch of a message, so a finishing run does not fold shut. */
const openMemory = new Map<string, boolean>();

type AgentResult = AgentRunResult & { message?: { content: string }; answer?: string };
const resultOf = (s: ExecutionSnapshot) => s.result as unknown as AgentResult | null;
const responseOf = (s: ExecutionSnapshot) => {
  const r = resultOf(s);
  return r?.response ?? r?.message?.content ?? r?.answer ?? null;
};

/** Sources of the run: the final result's, or (while running or failed) whatever the steps have retrieved so far. */
export function sourcesOf(s: ExecutionSnapshot): AgentSource[] {
  const final = resultOf(s)?.sources;
  if (final?.length) return final;
  const seen = new Map<number, AgentSource>();
  for (const n of s.nodes) {
    const refs = n.output?.source_references;
    if (Array.isArray(refs)) for (const r of refs as AgentSource[]) if (!seen.has(r.id)) seen.set(r.id, r);
  }
  return [...seen.values()];
}

function JsonBlock({ title, value, collapsedOver = 1500 }: { title: string; value: Record<string, unknown> | string | null | undefined; collapsedOver?: number }) {
  const [copied, setCopied] = useState(false);
  if (value == null || value === '') {
    return (
      <section>
        <h4 className="mb-1 font-semibold">{title}</h4>
        <p className="text-muted">{UNAVAILABLE}</p>
      </section>
    );
  }
  const text = typeof value === 'string' ? value : formatPayload(value);
  const copy = () =>
    void navigator.clipboard?.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  return (
    <section>
      <div className="mb-1 flex items-center justify-between gap-2">
        <h4 className="font-semibold">{title}</h4>
        <Button variant="ghost" className="!px-2 !py-0.5 text-xs" aria-label={`Copy ${title}`} onClick={copy}>
          {copied ? <Check className="size-3" /> : <Copy className="size-3" />}
          {copied ? 'Copied' : 'Copy'}
        </Button>
      </div>
      {text.length > collapsedOver ? (
        <details>
          <summary className="cursor-pointer text-muted">Large payload ({text.length.toLocaleString()} characters). Show</summary>
          <Code>{text}</Code>
        </details>
      ) : (
        <Code>{text}</Code>
      )}
    </section>
  );
}

export function NodeDetail({ snapshot, node }: { snapshot: ExecutionSnapshot; node: ExecutionNode }) {
  const detail = agentDetail(snapshot, node);
  const output = node.output ?? {};
  const models = list(output.models);
  const provider = providerOf(node.output);
  const unreported = typeof output.calls_without_usage === 'number' ? output.calls_without_usage : 0;
  const result = typeof output.result === 'string' ? output.result : null;
  const searchNode = node.agent_id === 'search';
  const tokens = (v: number | null | undefined) => (searchNode ? 'No model call' : known(v));
  return (
    <div className="space-y-4 p-4">
      <div>
        <h3 className="text-base font-semibold">{node.name}</h3>
        <p className="text-muted">{node.description}</p>
      </div>
      <dl className="divide-y divide-line">
        <Field label="Type">{titleCase(node.type)}</Field>
        <Field label="Status">
          <Status value={node.status} />
        </Field>
        <Field label="Agent">{node.agent_id ? (AGENT_NAMES[node.agent_id as AgentId] ?? node.agent_id) : 'Not an agent step'}</Field>
        <Field label="Started">{time(node.started_at)}</Field>
        <Field label="Ended">{time(node.completed_at)}</Field>
        <Field label="Duration">{node.duration_ms == null ? UNAVAILABLE : formatDuration(node.duration_ms)}</Field>
        <Field label="Provider">{provider ?? UNAVAILABLE}</Field>
        <Field label="Model">{models.length ? models.join(', ') : UNAVAILABLE}</Field>
        <Field label="Retries">{Math.max(0, node.attempts - 1)}</Field>
        <Field label="Input tokens">{tokens(node.usage?.input_tokens)}</Field>
        <Field label="Output tokens">{tokens(node.usage?.output_tokens)}</Field>
        <Field label="Total tokens">{tokens(node.usage?.total_tokens)}</Field>
        {unreported ? <Field label="Calls without usage">{unreported}</Field> : null}
      </dl>
      {node.error ? <ErrorNote error={`${node.error.code}: ${node.error.message}`} /> : null}
      {node.input ? (
        <section>
          <h4 className="mb-1 font-semibold">Input</h4>
          {detail.inputSummary ? <p className="mb-1 text-muted">{detail.inputSummary}</p> : null}
          <Code>{formatPayload(node.input)}</Code>
        </section>
      ) : (
        <p className="text-muted">Input: {UNAVAILABLE}</p>
      )}
      {node.output ? (
        <section>
          <h4 className="mb-1 font-semibold">Output</h4>
          <Code>{result ?? formatPayload(node.output)}</Code>
          {result && output.structured_data ? (
            <details className="mt-1">
              <summary className="cursor-pointer text-muted">Structured data</summary>
              <Code>{formatPayload(output.structured_data as Record<string, unknown>)}</Code>
            </details>
          ) : null}
        </section>
      ) : (
        <p className="text-muted">Output: {UNAVAILABLE}</p>
      )}
      {detail.sources.length ? (
        <section>
          <h4 className="mb-1 font-semibold">Related sources</h4>
          <Sources sources={detail.sources} />
        </section>
      ) : null}
      <section>
        <h4 className="mb-1 font-semibold">Logs</h4>
        {detail.logs.length ? <LogLines logs={detail.logs} /> : <p className="text-muted">No log lines for this step.</p>}
      </section>
      <details>
        <summary className="cursor-pointer text-muted">Execution metadata</summary>
        <dl className="mt-1 divide-y divide-line">
          <Field label="Step id">
            <span className="font-mono text-xs">{node.id}</span>
          </Field>
          <Field label="Execution id">
            <span className="font-mono text-xs">{node.execution_id}</span>
          </Field>
          <Field label="Attempts">{node.attempts}</Field>
          <Field label="Depends on">{node.depends_on.length ? node.depends_on.join(', ') : 'Nothing (starts first)'}</Field>
        </dl>
      </details>
    </div>
  );
}

function LogLines({ logs }: { logs: ExecutionSnapshot['logs'] }) {
  return (
    <ul className="space-y-1 font-mono text-xs">
      {logs.map((l) => (
        <li key={l.id} className={l.level === 'ERROR' ? 'text-bad' : l.level === 'WARNING' ? 'text-warn' : ''}>
          <span className="text-muted">{formatTime(l.timestamp)}</span> {l.level}
          {l.node_id ? <span className="text-muted"> [{l.node_id}]</span> : null} {l.message}
        </li>
      ))}
    </ul>
  );
}

const GROUPS = ['all', 'execution', 'orchestration', 'node', 'agent', 'quality'] as const;
type Group = (typeof GROUPS)[number];

function Timeline({ executionId, lastSeq }: { executionId: string; lastSeq: number }) {
  const [group, setGroup] = useState<Group>('all');
  const q = useQuery({ queryKey: ['events', executionId, lastSeq], queryFn: () => api.events(executionId), placeholderData: (p) => p });
  if (q.error && !q.data) return <ErrorNote error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <Skeleton />;
  const events: ExecutionEvent[] = q.data.events.filter((e) => group === 'all' || e.event_type.startsWith(`${group}.`));
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2">
        <label className="flex items-center gap-2 text-muted">
          Show
          <select aria-label="Event type" value={group} onChange={(e) => setGroup(e.target.value as Group)} className="rounded-md border border-line bg-panel px-2 py-1 text-ink">
            {GROUPS.map((g) => (
              <option key={g} value={g}>
                {g === 'all' ? 'All events' : `${titleCase(g)} events`}
              </option>
            ))}
          </select>
        </label>
        <span className="text-xs text-muted">
          {events.length} of {q.data.events.length}
        </span>
      </div>
      <div className="max-h-[420px] overflow-auto">
        <table className="data">
          <thead>
            <tr>
              <th>#</th>
              <th>Time</th>
              <th>Event</th>
              <th>Step</th>
              <th>Agent</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.event_id}>
                <td className="tabular-nums text-muted">{e.seq}</td>
                <td className="tabular-nums">{formatTime(e.timestamp)}</td>
                <td className="font-mono text-xs">{e.event_type}</td>
                <td>{e.node_id ?? '—'}</td>
                <td>{e.agent_id ?? '—'}</td>
                <td>{e.status ? <Status value={e.status} /> : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!events.length ? <Empty title="No events of this type" /> : null}
      </div>
    </div>
  );
}

function LogsTab({ snapshot }: { snapshot: ExecutionSnapshot }) {
  const [search, setSearch] = useState('');
  const [level, setLevel] = useState('all');
  const [node, setNode] = useState('all');
  const [copied, setCopied] = useState(false);
  const errors = [
    ...(snapshot.error ? [{ where: 'Execution', text: `${snapshot.error.code}: ${snapshot.error.message}` }] : []),
    ...snapshot.nodes.filter((n) => n.error).map((n) => ({ where: n.name, text: `${n.error!.code}: ${n.error!.message}` })),
  ];
  const needle = search.trim().toLowerCase();
  const logs = snapshot.logs.filter(
    (l) => (level === 'all' || l.level === level) && (node === 'all' || l.node_id === node) && (!needle || l.message.toLowerCase().includes(needle)),
  );
  const copy = () =>
    void navigator.clipboard
      ?.writeText(logs.map((l) => `${l.timestamp} ${l.level}${l.node_id ? ` [${l.node_id}]` : ''} ${l.message}`).join('\n'))
      .then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      });
  return (
    <div className="space-y-3 p-4">
      <section aria-label="Errors">
        <h4 className="mb-1 font-semibold">Errors</h4>
        {errors.length ? (
          <ul className="space-y-1">
            {errors.map((e, i) => (
              <li key={i}>
                <span className="font-semibold">{e.where}</span> <span className="text-bad">{e.text}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted">No errors reported.</p>
        )}
      </section>
      <section aria-label="Log lines">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <h4 className="mr-auto font-semibold">Logs</h4>
          <input aria-label="Search logs" type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search logs" className="rounded-md border border-line bg-bg px-2 py-1" />
          <select aria-label="Severity" value={level} onChange={(e) => setLevel(e.target.value)} className="rounded-md border border-line bg-panel px-2 py-1">
            <option value="all">All severities</option>
            <option value="INFO">Info</option>
            <option value="WARNING">Warning</option>
            <option value="ERROR">Error</option>
          </select>
          <select aria-label="Step" value={node} onChange={(e) => setNode(e.target.value)} className="max-w-40 rounded-md border border-line bg-panel px-2 py-1">
            <option value="all">All steps</option>
            {snapshot.nodes.map((n) => (
              <option key={n.id} value={n.id}>
                {n.name}
              </option>
            ))}
          </select>
          <Button variant="secondary" disabled={!logs.length} onClick={copy}>
            {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
            {copied ? 'Copied' : 'Copy logs'}
          </Button>
        </div>
        {logs.length ? (
          <div className="max-h-[360px] overflow-auto">
            <LogLines logs={logs} />
          </div>
        ) : (
          <p className="text-muted">{snapshot.logs.length ? 'No log lines match these filters.' : 'No logs were recorded.'}</p>
        )}
      </section>
    </div>
  );
}

function SourcesTab({ snapshot }: { snapshot: ExecutionSnapshot }) {
  const sources = sourcesOf(snapshot);
  if (!sources.length) {
    return <Empty title="No sources">This run did not retrieve web sources, or has not retrieved any yet.</Empty>;
  }
  return (
    <ol className="divide-y divide-line">
      {sources.map((s) => (
        <li key={s.id} className="space-y-0.5 px-4 py-3">
          <p className="flex items-start gap-2">
            <span className="tabular-nums text-muted">[{s.id}]</span>
            <span className="min-w-0 flex-1 font-medium break-words">{s.title}</span>
            {/^https?:\/\//i.test(s.url) ? (
              <a href={s.url} target="_blank" rel="noopener noreferrer" className="inline-flex shrink-0 items-center gap-1 text-accent" aria-label={`Open source ${s.id}: ${s.title}`}>
                Open <ExternalLink aria-hidden className="size-3" />
              </a>
            ) : null}
          </p>
          <p className="break-all text-xs text-muted">{s.url}</p>
          <p className="text-xs text-muted">
            {s.domain} · Published {s.published_date ?? UNAVAILABLE} · Retrieved {formatDateTime(s.retrieved_at)} ·{' '}
            {s.cited === undefined ? 'Citation status unavailable' : s.cited ? 'Cited in the response' : 'Not cited'}
            {s.flags.includes('possible_prompt_injection') ? ' · instruction-like text removed' : ''}
          </p>
          {s.snippet ? <p className="text-sm">{s.snippet}</p> : null}
        </li>
      ))}
    </ol>
  );
}

function DataTab({ snapshot, node }: { snapshot: ExecutionSnapshot; node: ExecutionNode }) {
  const [pick, setPick] = useState(node.id);
  const chosen = snapshot.nodes.find((n) => n.id === pick) ?? node;
  const result = snapshot.result;
  return (
    <div className="space-y-4 p-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <JsonBlock title="Execution input (approved query)" value={snapshot.query} />
        <JsonBlock title="Final output" value={result} />
      </div>
      <section className="space-y-3 border-t border-line pt-3">
        <label className="flex flex-wrap items-center gap-2">
          <span className="font-semibold">Step / agent</span>
          <select aria-label="Step" value={chosen.id} onChange={(e) => setPick(e.target.value)} className="rounded-md border border-line bg-panel px-2 py-1">
            {snapshot.nodes.map((n) => (
              <option key={n.id} value={n.id}>
                {n.name}
              </option>
            ))}
          </select>
        </label>
        <div className="grid gap-4 lg:grid-cols-2">
          <JsonBlock title="Step input" value={chosen.input} />
          <JsonBlock title="Step output" value={chosen.output} />
        </div>
      </section>
    </div>
  );
}

function UsageTab({ snapshot }: { snapshot: ExecutionSnapshot }) {
  const calls = useQuery({ queryKey: ['usage-executions'], queryFn: () => api.usageExecutions(100), staleTime: 10_000 });
  const total = snapshot.usage ?? resultOf(snapshot)?.usage ?? null;
  const steps = snapshot.nodes.filter((n) => n.agent_id || n.id === 'agent_routing');
  const recorded = calls.data?.executions.find((e) => e.execution_id === snapshot.execution_id);
  const models = useMemo(() => {
    const by = new Map<string, { agents: string[]; tokens: number | null; exact: boolean }>();
    for (const n of steps) {
      const used = list(n.output?.models);
      for (const m of used) {
        const row = by.get(m) ?? { agents: [], tokens: 0, exact: true };
        row.agents.push(n.name);
        // Provider usage is reported per step, so it can be pinned to a model only when the step used just that one.
        if (used.length === 1 && n.usage?.total_tokens != null) row.tokens = (row.tokens ?? 0) + n.usage.total_tokens;
        else row.exact = false;
        by.set(m, row);
      }
    }
    return [...by.entries()];
  }, [steps]);
  const providers = [...new Set(steps.map((n) => providerOf(n.output)).filter((p): p is string => p !== null))];
  return (
    <div className="space-y-4 p-4">
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-line bg-line md:grid-cols-4">
        {[
          ['Input tokens', known(total?.input_tokens)],
          ['Output tokens', known(total?.output_tokens)],
          ['Total tokens', known(total?.total_tokens)],
          ['Model calls', recorded ? String(recorded.model_calls) : calls.isLoading ? 'Loading…' : UNAVAILABLE],
        ].map(([label, value]) => (
          <div key={label} className="bg-panel px-3 py-2">
            <dt className="text-xs text-muted">{label}</dt>
            <dd className="text-lg font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-xs text-muted">
        Source: {total ? (total.source === 'provider' ? 'reported by the AI provider' : 'no usage reported by the provider') : 'not reported'}
        {recorded?.calls_without_usage ? ` · ${recorded.calls_without_usage} call(s) reported no usage` : ''}
        {providers.length ? ` · Provider: ${providers.join(', ')}` : ''}
      </p>
      <section>
        <h4 className="mb-1 font-semibold">Per agent</h4>
        <div className="overflow-x-auto">
          <table className="data">
            <thead>
              <tr>
                <th>Agent</th>
                <th>Model</th>
                <th className="text-right">Input</th>
                <th className="text-right">Output</th>
                <th className="text-right">Total</th>
              </tr>
            </thead>
            <tbody>
              {steps.map((n) => {
                const search = n.agent_id === 'search';
                const cell = (v: number | null | undefined) => (search ? 'No model call' : known(v));
                const used = list(n.output?.models);
                return (
                  <tr key={n.id}>
                    <td>{n.name}</td>
                    <td>{used.length ? used.join(', ') : UNAVAILABLE}</td>
                    <td className="text-right tabular-nums">{cell(n.usage?.input_tokens)}</td>
                    <td className="text-right tabular-nums">{cell(n.usage?.output_tokens)}</td>
                    <td className="text-right tabular-nums">{cell(n.usage?.total_tokens)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
      <section>
        <h4 className="mb-1 font-semibold">Per model</h4>
        {models.length ? (
          <div className="overflow-x-auto">
            <table className="data">
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Used by</th>
                  <th className="text-right">Total tokens</th>
                </tr>
              </thead>
              <tbody>
                {models.map(([model, row]) => (
                  <tr key={model}>
                    <td className="font-mono text-xs">{model}</td>
                    <td>{row.agents.join(', ')}</td>
                    <td className="text-right tabular-nums" title={row.exact ? undefined : 'Usage is reported per agent, and this agent used more than one model.'}>
                      {row.exact && row.tokens != null ? row.tokens : UNAVAILABLE}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-muted">No model was reported for this run.</p>
        )}
      </section>
    </div>
  );
}


type StepTab = 'details' | 'input' | 'output' | 'logs' | 'events' | 'sources' | 'tokens';
const STEP_TABS: { key: StepTab; label: string }[] = [
  { key: 'details', label: 'Details' },
  { key: 'input', label: 'Input' },
  { key: 'output', label: 'Output' },
  { key: 'logs', label: 'Logs' },
  { key: 'events', label: 'Events' },
  { key: 'sources', label: 'Sources' },
  { key: 'tokens', label: 'Tokens & Usage' },
];

/** The selected step, below the step row. Switching steps replaces this area; nothing else changes. */
export function StepDetails({ snapshot, node, onClose }: { snapshot: ExecutionSnapshot; node: ExecutionNode; onClose?: () => void }) {
  const [tab, setTab] = useState<StepTab>('details');
  const detail = agentDetail(snapshot, node);
  const output = node.output ?? {};
  const models = list(output.models);
  const provider = providerOf(node.output);
  const search = node.agent_id === 'search';
  const tokens = (v: number | null | undefined) => (search ? 'No model call' : known(v));
  const result = typeof output.result === 'string' ? output.result : null;
  const sources = detail.sources.length ? detail.sources : node.id === 'final_response' ? sourcesOf(snapshot) : [];
  const nodeLogs = snapshot.logs.filter((l) => l.node_id === node.id);
  const metrics: [string, string][] = [
    ['Duration', node.duration_ms == null ? UNAVAILABLE : formatDuration(node.duration_ms)],
    ['Input tokens', tokens(node.usage?.input_tokens)],
    ['Output tokens', tokens(node.usage?.output_tokens)],
    ['Total tokens', tokens(node.usage?.total_tokens)],
  ];
  const excerpt = result ?? (node.output ? formatPayload(node.output) : null);
  return (
    <div className="px-6 py-4 lg:px-8">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-base font-semibold">{node.name}</h3>
          <p className="text-muted">{node.description}</p>
        </div>
        <div className="flex items-center gap-3">
          <Status value={node.status} />
          {onClose ? (
            <Button variant="ghost" aria-label="Close step details" className="!px-2 !py-0.5" onClick={onClose}>
              <X className="size-4" />
            </Button>
          ) : null}
        </div>
      </div>
      <dl className="mt-3 grid grid-cols-2 divide-x divide-line overflow-hidden rounded-md border border-line md:grid-cols-4">
        {metrics.map(([label, value]) => (
          <div key={label} className="px-3 py-2">
            <dt className="text-xs text-muted">{label}</dt>
            <dd className="font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {node.error ? (
        <div className="mt-3">
          <ErrorNote error={`${node.error.code}: ${node.error.message}`} />
        </div>
      ) : null}
      <div className="mt-3 border-b border-line">
        <Tabs value={tab} options={STEP_TABS} onChange={setTab} />
      </div>
      <div className="pt-3">
        {tab === 'details' ? (
          <div className="grid gap-x-8 gap-y-4 md:grid-cols-2">
            <dl className="divide-y divide-line self-start">
              <Field label="Status">
                <Status value={node.status} />
              </Field>
              <Field label="Agent">{node.agent_id ? (AGENT_NAMES[node.agent_id as AgentId] ?? node.agent_id) : 'Not an agent step'}</Field>
              <Field label="Type">{titleCase(node.type)}</Field>
              <Field label="Provider">{provider ?? UNAVAILABLE}</Field>
              <Field label="Model">{models.length ? models.join(', ') : UNAVAILABLE}</Field>
              <Field label="Started">{time(node.started_at)}</Field>
              <Field label="Ended">{time(node.completed_at)}</Field>
              <Field label="Retries">{Math.max(0, node.attempts - 1)}</Field>
              <Field label="Depends on">{node.depends_on.length ? node.depends_on.join(', ') : 'Nothing (starts first)'}</Field>
            </dl>
            <section aria-label="Output extract">
              <div className="mb-1 flex items-center justify-between">
                <h4 className="font-semibold">Output</h4>
                {excerpt && excerpt.length > 600 ? (
                  <button type="button" className="text-accent" onClick={() => setTab('output')}>
                    View full response
                  </button>
                ) : null}
              </div>
              {excerpt ? <Code>{excerpt.length > 600 ? `${excerpt.slice(0, 600)}…` : excerpt}</Code> : <p className="text-muted">{UNAVAILABLE}</p>}
            </section>
          </div>
        ) : null}
        {tab === 'input' ? <JsonBlock title="Step input" value={node.input} /> : null}
        {tab === 'output' ? <JsonBlock title="Step output" value={result ?? node.output} collapsedOver={6000} /> : null}
        {tab === 'logs' ? (nodeLogs.length ? <LogLines logs={nodeLogs} /> : <p className="text-muted">No log lines for this step.</p>) : null}
        {tab === 'events' ? <StepEvents executionId={snapshot.execution_id} lastSeq={snapshot.last_seq} nodeId={node.id} /> : null}
        {tab === 'sources' ? sources.length ? <Sources sources={sources} /> : <p className="text-muted">This step has no sources.</p> : null}
        {tab === 'tokens' ? (
          <dl className="max-w-md divide-y divide-line">
            <Field label="Input tokens">{tokens(node.usage?.input_tokens)}</Field>
            <Field label="Output tokens">{tokens(node.usage?.output_tokens)}</Field>
            <Field label="Total tokens">{tokens(node.usage?.total_tokens)}</Field>
            <Field label="Reported by">{node.usage ? (node.usage.source === 'provider' ? 'The AI provider' : 'Nothing reported') : UNAVAILABLE}</Field>
            <Field label="Model">{models.length ? models.join(', ') : UNAVAILABLE}</Field>
            <Field label="Calls without usage">{typeof output.calls_without_usage === 'number' ? output.calls_without_usage : UNAVAILABLE}</Field>
          </dl>
        ) : null}
      </div>
    </div>
  );
}

function StepEvents({ executionId, lastSeq, nodeId }: { executionId: string; lastSeq: number; nodeId: string }) {
  const q = useQuery({ queryKey: ['events', executionId, lastSeq], queryFn: () => api.events(executionId), placeholderData: (p) => p });
  if (q.error && !q.data) return <ErrorNote error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <Skeleton rows={2} />;
  const events = q.data.events.filter((e) => e.node_id === nodeId);
  if (!events.length) return <p className="text-muted">No events for this step.</p>;
  return (
    <ul className="space-y-1 font-mono text-xs">
      {events.map((e) => (
        <li key={e.event_id}>
          <span className="text-muted">
            #{e.seq} {formatTime(e.timestamp)}
          </span>{' '}
          {e.event_type}
          {e.status ? <span className="text-muted"> · {e.status}</span> : null}
        </li>
      ))}
    </ul>
  );
}

function downloadJson(name: string, value: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

function Fact({ icon, label, children }: { icon?: React.ReactNode; label: string; children: React.ReactNode }) {
  return (
    <div className="flex shrink-0 items-center gap-2 whitespace-nowrap px-3 first:pl-0">
      {icon ? (
        <span aria-hidden className="text-muted">
          {icon}
        </span>
      ) : null}
      <span>
        <span className="block text-[11px] leading-4 text-muted">{label}</span>
        <span className="block text-xs font-semibold leading-4 tabular-nums">{children}</span>
      </span>
    </div>
  );
}

/** Execution facts, with Replay, Export and more actions. Real server values only. */
export function ExecutionSummary({ snapshot, linkToTrace, connection, cancellable = false, cost }: { snapshot: ExecutionSnapshot; linkToTrace: boolean; connection?: keyof typeof CONNECTION; cancellable?: boolean; cost?: { estimated: string; actual: string; note: string } }) {
  const [copied, setCopied] = useState(false);
  const [cancelError, setCancelError] = useState<unknown>(null);
  const active = snapshot.status === 'running' || snapshot.status === 'pending';
  const usage = snapshot.usage ?? resultOf(snapshot)?.usage ?? null;
  const finished = snapshot.status === 'completed' || snapshot.status === 'failed' || snapshot.status === 'cancelled';
  const id = encodeURIComponent(snapshot.execution_id);
  return (
    <div className="flex items-center justify-between gap-3 border-b border-line px-3 py-1.5 lg:px-5">
      <div className="flex min-w-0 flex-1 items-center divide-x divide-line overflow-x-auto">
        <Fact label="Execution ID">
          <span className="block max-w-[11rem] truncate font-mono" title={snapshot.execution_id}>
            {snapshot.execution_id}
          </span>
        </Fact>
        <Fact icon={<Calendar className="size-4" />} label="Started">
          {formatDateTime(snapshot.started_at ?? snapshot.created_at)}
        </Fact>
        <Fact icon={<Clock className="size-4" />} label="Duration">
          {snapshot.completed_at && snapshot.duration_ms != null ? formatDuration(snapshot.duration_ms) : finished ? UNAVAILABLE : 'Running'}
        </Fact>
        <Fact icon={<Coins className="size-4" />} label="Total tokens">
          {usage?.total_tokens != null ? usage.total_tokens.toLocaleString() : UNAVAILABLE}
        </Fact>
        {cost ? (
          <>
            <Fact label="Estimated cost">
              <span title={cost.note}>{cost.estimated}</span>
            </Fact>
            <Fact label="Actual cost">
              <span title={cost.note} className={cost.actual === UNAVAILABLE ? '' : 'text-ok'}>
                {cost.actual}
              </span>
            </Fact>
          </>
        ) : null}
        <Fact label="Status">
          <Status value={snapshot.status} />
        </Fact>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        {connection && active ? (
          <span role="status" className={`mr-1 hidden text-xs 2xl:inline ${connection === 'offline' ? 'text-bad' : 'text-muted'}`}>
            {CONNECTION[connection]}
          </span>
        ) : null}
        {cancelError ? <span role="alert" className="mr-2 text-xs text-bad">{cancelError instanceof Error ? cancelError.message : 'Could not cancel.'}</span> : null}
        {cancellable && active ? (
          <Button variant="danger" onClick={() => void api.cancel(snapshot.execution_id).then(() => setCancelError(null), setCancelError)}>
            Cancel
          </Button>
        ) : null}
        {finished ? (
          <Link href={`/replay/${id}`} className="inline-flex items-center gap-1.5 rounded-md border border-line px-3 py-1.5 text-sm font-medium hover:bg-subtle">
            <History className="size-4" /> <span className="sr-only sm:not-sr-only">Replay</span>
          </Link>
        ) : null}
        <Button onClick={() => downloadJson(`${snapshot.execution_id}.json`, snapshot)}>
          <Download className="size-4" /> <span className="sr-only sm:not-sr-only">Export</span>
        </Button>
        <details className="relative">
          <summary aria-label="More options" className="flex size-8 cursor-pointer list-none items-center justify-center rounded-md border border-line hover:bg-subtle">
            <Ellipsis className="size-4" />
          </summary>
          <div className="absolute right-0 z-20 mt-1 w-48 rounded-md border border-line bg-panel p-1 shadow-md">
            <button
              type="button"
              className="block w-full rounded px-2 py-1.5 text-left hover:bg-subtle"
              onClick={() =>
                void navigator.clipboard?.writeText(snapshot.execution_id).then(() => {
                  setCopied(true);
                  setTimeout(() => setCopied(false), 1500);
                })
              }>
              {copied ? 'Copied' : 'Copy execution ID'}
            </button>
            {linkToTrace ? (
              <Link href={`/executions/${id}`} className="block rounded px-2 py-1.5 hover:bg-subtle">
                Open trace page
              </Link>
            ) : null}
          </div>
        </details>
      </div>
    </div>
  );
}

type Tab = 'workflow' | 'response' | 'timeline' | 'logs' | 'sources' | 'data' | 'usage';
const TABS: { key: Tab; label: string }[] = [
  { key: 'workflow', label: 'Workflow' },
  { key: 'response', label: 'Response' },
  { key: 'timeline', label: 'Event Timeline' },
  { key: 'logs', label: 'Logs' },
  { key: 'sources', label: 'Sources' },
  { key: 'data', label: 'Input / Output' },
  { key: 'usage', label: 'Tokens & Usage' },
];

const CONNECTION = {
  connecting: 'Connecting…',
  live: 'Live updates connected',
  polling: 'Live connection unavailable; checking periodically',
  offline: 'Connection lost; retrying',
  closed: 'Finished',
} as const;

interface Props {
  executionId: string;
  /** Kept summary of the run, shown while the panel is closed and when the server no longer has the execution. */
  saved?: RunRecord;
  defaultOpen?: boolean;
  /** Show the link to the standalone trace page (not needed on that page itself). */
  linkToTrace?: boolean;
}

export function ExecutionPanel({ executionId, saved, defaultOpen = false, linkToTrace = false }: Props) {
  const [open, setOpenState] = useState(() => {
    if (!openMemory.has(executionId)) openMemory.set(executionId, defaultOpen);
    return openMemory.get(executionId)!;
  });
  const setOpen = (v: boolean) => {
    openMemory.set(executionId, v);
    setOpenState(v);
  };
  const [tab, setTab] = useState<Tab>('workflow');
  const [picked, setPicked] = useState<string | null>(null);
  const [cancelError, setCancelError] = useState<unknown>(null);
  const [graphView, setGraphView] = useState(false);
  // Closed panels of past messages cost nothing: no request or connection until they are opened.
  const { snapshot, connection, error } = useLiveExecution(open ? executionId : null);
  const gone = !snapshot && error?.code === 'execution_not_found';

  const running = snapshot ? snapshot.status === 'running' || snapshot.status === 'pending' : false;
  const status = snapshot?.status ?? saved?.status ?? null;
  const agents = snapshot?.orchestration ? snapshot.orchestration.selected_agents.map((a) => AGENT_NAMES[a] ?? a) : (saved?.selected ?? []);
  const durationMs = snapshot ? (snapshot.completed_at ? snapshot.duration_ms : null) : (saved?.durationMs ?? null);
  const usage = snapshot ? (snapshot.usage ?? resultOf(snapshot)?.usage ?? null) : (saved?.usage ?? null);
  const finished = status === 'completed' || status === 'failed' || status === 'cancelled';
  const Chevron = open ? ChevronDown : ChevronRight;

  const node = snapshot
    ? (snapshot.nodes.find((n) => n.id === picked) ??
      snapshot.nodes.find((n) => n.status === 'running') ??
      snapshot.nodes.find((n) => n.status === 'failed') ??
      snapshot.nodes.at(-1) ??
      null)
    : null;
  const response = snapshot ? responseOf(snapshot) : null;

  return (
    <section aria-label="Workflow execution" className="@container rounded-lg border border-line bg-panel shadow-xs">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex min-w-0 flex-1 items-center gap-2 text-left">
          <Chevron aria-hidden className="size-4 shrink-0 text-muted" />
          <span className="min-w-0">
            <span className="flex flex-wrap items-center gap-x-3">
              <span className="font-semibold">Workflow Execution</span>
              <span className="font-mono text-xs text-muted" title={executionId}>
                {shortId(executionId)}
              </span>
              {status ? <Status value={status} /> : null}
            </span>
            <span className="block truncate text-xs text-muted">
              {agents.length ? agents.join(' · ') : 'Agents not selected yet'}
              {durationMs != null ? ` · ${formatDuration(durationMs)}` : running ? ' · running' : ''}
              {finished || usage ? ` · ${usage?.total_tokens != null ? `${usage.total_tokens} tokens` : 'Tokens unavailable'}` : ''}
            </span>
          </span>
        </button>
        <div className="flex items-center gap-2">
          {open && snapshot ? (
            <span role="status" className={`hidden text-xs sm:inline ${connection === 'offline' ? 'text-bad' : 'text-muted'}`}>
              {CONNECTION[connection]}
            </span>
          ) : null}
          {running ? (
            <Button variant="danger" onClick={() => void api.cancel(executionId).then(() => setCancelError(null), setCancelError)}>
              Cancel
            </Button>
          ) : null}
        </div>
      </div>
      {cancelError ? (
        <div className="px-3 pb-2">
          <ErrorNote error={cancelError} />
        </div>
      ) : null}

      {open ? (
        <div className="border-t border-line">
          {!snapshot ? (
            gone ? (
              <div className="space-y-1 p-4">
                <p className="font-medium">The full trace is no longer available.</p>
                <p className="text-muted">
                  The server keeps executions in memory for a limited time, and it may have restarted. The reply and the summary saved with it are still shown.
                </p>
                {saved?.steps.length ? (
                  <ul className="mt-2 space-y-0.5">
                    {saved.steps.map((s) => (
                      <li key={s.nodeId} className="flex flex-wrap gap-x-3">
                        <span>{s.name}</span>
                        <Status value={s.status} />
                        <span className="text-muted">{s.durationMs != null ? formatDuration(s.durationMs) : ''}</span>
                        <span className="text-muted">{s.status === 'completed' ? (s.agentId === 'search' ? 'no model tokens' : usageLine(s.usage)) : ''}</span>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : error ? (
              <div className="p-4">
                <ErrorNote error={error.message} />
              </div>
            ) : (
              <Skeleton rows={5} />
            )
          ) : (
            <>
              <ExecutionSummary snapshot={snapshot} linkToTrace={linkToTrace} />
              <div className="border-b border-line px-3 py-2">
                <Tabs value={tab} options={TABS} onChange={setTab} />
              </div>
              {tab === 'workflow' ? (
                <div>
                  <div className="flex items-center justify-between gap-2 px-4 pt-3">
                    <h3 className="font-semibold">{graphView ? 'Workflow graph' : 'Workflow'}</h3>
                    <Button variant="ghost" aria-pressed={graphView} onClick={() => setGraphView((v) => !v)}>
                      <Network className="size-4" /> {graphView ? 'Step view' : 'Graph view'}
                    </Button>
                  </div>
                  {graphView ? (
                    <div className="grid @3xl:grid-cols-[minmax(0,1fr)_340px]">
                      <div className="h-[460px] min-w-0 @3xl:h-[560px]">
                        <WorkflowGraph snapshot={snapshot} selected={node?.id ?? null} onSelect={setPicked} />
                      </div>
                      <div className="max-h-[420px] overflow-auto border-t border-line @3xl:max-h-[560px] @3xl:border-t-0 @3xl:border-l">
                        {node ? <NodeDetail snapshot={snapshot} node={node} /> : <Empty title="No steps yet" />}
                      </div>
                    </div>
                  ) : (
                    <>
                      <WorkflowSteps snapshot={snapshot} selected={node?.id ?? null} onSelect={setPicked} />
                      <div className="border-t border-line">
                        {node ? <StepDetails key={node.id} snapshot={snapshot} node={node} /> : <Empty title="No steps yet" />}
                      </div>
                    </>
                  )}
                </div>
              ) : null}
              {tab === 'response' ? (
                response ? (
                  <div className="max-h-[560px] max-w-3xl overflow-auto p-4">
                    <Markdown>{response}</Markdown>
                  </div>
                ) : (
                  <Empty title={running ? 'Still running' : 'No response was produced'}>
                    {snapshot.error ? `${snapshot.error.code}: ${snapshot.error.message}` : undefined}
                  </Empty>
                )
              ) : null}
              {tab === 'timeline' ? <Timeline executionId={executionId} lastSeq={snapshot.last_seq} /> : null}
              {tab === 'logs' ? <LogsTab snapshot={snapshot} /> : null}
              {tab === 'sources' ? <SourcesTab snapshot={snapshot} /> : null}
              {tab === 'data' && node ? <DataTab snapshot={snapshot} node={node} /> : null}
              {tab === 'usage' ? <UsageTab snapshot={snapshot} /> : null}
            </>
          )}
        </div>
      ) : null}
    </section>
  );
}
