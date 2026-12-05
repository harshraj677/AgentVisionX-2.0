'use client';
/** One execution: the graph, the selected step's details, and tabs for the whole run. Used by the trace page and the
 *  workflow visualizer. */
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import { useState } from 'react';

import { agentDetail } from '@/services/agentView';
import { formatPayload } from '@/services/executionState';
import { runRecord, usageLine } from '@/services/runRecord';
import type { AgentRunResult } from '@/types/agents';
import type { ExecutionNode, ExecutionSnapshot } from '@/types/execution';

import { api } from '~/lib/api';
import { formatDateTime, formatDuration, formatTime, titleCase } from '~/lib/format';
import { useLiveExecution } from '~/lib/live';

import { WorkflowGraph } from './graph';
import { Markdown, Sources } from './markdown';
import { Button, Code, Empty, ErrorNote, Field, Panel, Skeleton, Status, Tabs } from './ui';

const list = (v: unknown): string[] => (Array.isArray(v) ? v.map(String) : []);
const known = (v: number | null | undefined) => (v == null ? 'Unavailable' : String(v));

export function NodeDetail({ snapshot, node }: { snapshot: ExecutionSnapshot; node: ExecutionNode }) {
  const detail = agentDetail(snapshot, node);
  const output = node.output ?? {};
  const models = list(output.models);
  const provider = typeof output.provider === 'string' ? output.provider : null;
  const unreported = typeof output.calls_without_usage === 'number' ? output.calls_without_usage : 0;
  const result = typeof output.result === 'string' ? output.result : null;
  const searchNode = node.agent_id === 'search';
  return (
    <div className="space-y-4 p-4">
      <div>
        <h3 className="text-base font-semibold">{node.name}</h3>
        <p className="text-muted">{node.description}</p>
      </div>
      <dl className="divide-y divide-line">
        <Field label="Status">
          <Status value={node.status} />
        </Field>
        <Field label="Started">{node.started_at ? formatTime(node.started_at) : '—'}</Field>
        <Field label="Ended">{node.completed_at ? formatTime(node.completed_at) : '—'}</Field>
        <Field label="Duration">{formatDuration(node.duration_ms)}</Field>
        <Field label="Model / provider">{models.length ? models.join(', ') : (provider ?? '—')}</Field>
        <Field label="Retries">{Math.max(0, node.attempts - 1)}</Field>
        <Field label="Input tokens">{searchNode ? 'No model call' : known(node.usage?.input_tokens)}</Field>
        <Field label="Output tokens">{searchNode ? 'No model call' : known(node.usage?.output_tokens)}</Field>
        <Field label="Total tokens">{searchNode ? 'No model call' : known(node.usage?.total_tokens)}</Field>
        {unreported ? <Field label="Calls without usage">{unreported}</Field> : null}
      </dl>
      {node.error ? <ErrorNote error={`${node.error.code}: ${node.error.message}`} /> : null}
      {node.input ? (
        <section>
          <h4 className="mb-1 font-semibold">Input</h4>
          {detail.inputSummary ? <p className="mb-1 text-muted">{detail.inputSummary}</p> : null}
          <Code>{formatPayload(node.input)}</Code>
        </section>
      ) : null}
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
      ) : null}
      {detail.sources.length ? (
        <section>
          <h4 className="mb-1 font-semibold">Sources</h4>
          <Sources sources={detail.sources} />
        </section>
      ) : null}
      <section>
        <h4 className="mb-1 font-semibold">Logs</h4>
        {detail.logs.length ? <Logs logs={detail.logs} /> : <p className="text-muted">No log lines for this step.</p>}
      </section>
    </div>
  );
}

function Logs({ logs }: { logs: ExecutionSnapshot['logs'] }) {
  return (
    <ul className="space-y-1 font-mono text-xs">
      {logs.map((l) => (
        <li key={l.id} className={l.level === 'ERROR' ? 'text-bad' : l.level === 'WARNING' ? 'text-warn' : ''}>
          <span className="text-muted">{formatTime(l.timestamp)}</span> {l.level} {l.message}
        </li>
      ))}
    </ul>
  );
}

function Timeline({ executionId, lastSeq }: { executionId: string; lastSeq: number }) {
  const q = useQuery({ queryKey: ['events', executionId, lastSeq], queryFn: () => api.events(executionId), placeholderData: (p) => p });
  if (q.error) return <ErrorNote error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <Skeleton />;
  return (
    <div className="overflow-x-auto">
      <table className="data">
        <thead>
          <tr>
            <th>#</th>
            <th>Time</th>
            <th>Event</th>
            <th>Step</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody>
          {q.data.events.map((e) => (
            <tr key={e.event_id}>
              <td className="tabular-nums text-muted">{e.seq}</td>
              <td className="tabular-nums">{formatTime(e.timestamp)}</td>
              <td className="font-mono text-xs">{e.event_type}</td>
              <td>{e.node_id ?? '—'}</td>
              <td>{e.status ? <Status value={e.status} /> : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type Tab = 'response' | 'timeline' | 'logs' | 'sources' | 'errors' | 'data';
const TABS: { key: Tab; label: string }[] = [
  { key: 'response', label: 'Response' },
  { key: 'timeline', label: 'Event timeline' },
  { key: 'logs', label: 'Logs' },
  { key: 'sources', label: 'Sources' },
  { key: 'errors', label: 'Errors' },
  { key: 'data', label: 'Input / output' },
];

const CONNECTION = {
  connecting: 'Connecting…',
  live: 'Live updates connected',
  polling: 'Live connection unavailable; checking periodically',
  offline: 'Connection lost; retrying',
  closed: 'Finished',
} as const;

export function Trace({ executionId }: { executionId: string }) {
  const { snapshot, connection, error } = useLiveExecution(executionId);
  const [picked, setPicked] = useState<string | null>(null);
  const [details, setDetails] = useState(true);
  const [tab, setTab] = useState<Tab>('response');
  const [cancelError, setCancelError] = useState<unknown>(null);

  if (!snapshot) {
    return error ? (
      <ErrorNote error={error.code === 'execution_not_found' ? 'This trace is not available. It may have passed the history retention, predate history, or belong to someone else.' : error.message} />
    ) : (
      <Panel>
        <Skeleton rows={6} />
      </Panel>
    );
  }

  const running = snapshot.status === 'running' || snapshot.status === 'pending';
  // Until the user picks a step, follow the one that is running (or failed).
  const node =
    snapshot.nodes.find((n) => n.id === picked) ??
    snapshot.nodes.find((n) => n.status === 'running') ??
    snapshot.nodes.find((n) => n.status === 'failed') ??
    snapshot.nodes.at(-1)!;
  const record = runRecord(snapshot);
  const result = snapshot.result as unknown as (AgentRunResult & { message?: { content: string }; answer?: string }) | null;
  const response = result?.response ?? result?.message?.content ?? result?.answer ?? null;
  const errors = [
    ...(snapshot.error ? [{ where: 'Execution', text: `${snapshot.error.code}: ${snapshot.error.message}` }] : []),
    ...snapshot.nodes.filter((n) => n.error).map((n) => ({ where: n.name, text: `${n.error!.code}: ${n.error!.message}` })),
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-base font-semibold">{snapshot.query ?? 'Query not shown until the privacy check passes'}</p>
          <p className="flex flex-wrap items-center gap-x-3 text-muted">
            <Status value={snapshot.status} />
            <span>{titleCase(record.category ?? snapshot.workflow)}</span>
            <span>{formatDateTime(snapshot.created_at)}</span>
            {snapshot.duration_ms != null && !running ? <span>{formatDuration(snapshot.duration_ms)}</span> : null}
            {snapshot.status === 'completed' ? <span>{usageLine(snapshot.usage)} tokens</span> : null}
            {record.quality ? <span className={record.qualityOk ? 'text-ok' : 'text-warn'}>Quality: {record.quality}</span> : null}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <span role="status" className={`text-xs ${connection === 'offline' ? 'text-bad' : 'text-muted'}`}>
            {CONNECTION[connection]}
          </span>
          {running ? null : (
            <Link href={`/replay/${executionId}`} className="rounded-md px-3 py-1.5 text-sm font-medium text-accent hover:bg-subtle">
              Replay
            </Link>
          )}
          <Button variant="ghost" aria-pressed={!details} onClick={() => setDetails((v) => !v)}>
            {details ? 'Hide details' : 'Show details'}
          </Button>
          {running ? (
            <Button variant="danger" onClick={() => api.cancel(executionId).then(() => setCancelError(null), setCancelError)}>
              Cancel
            </Button>
          ) : null}
        </div>
      </div>
      {cancelError ? <ErrorNote error={cancelError} /> : null}

      <div className={`grid gap-4 ${details ? 'xl:grid-cols-[minmax(0,1fr)_340px]' : ''}`}>
        <Panel className="h-[480px] overflow-hidden">
          <WorkflowGraph snapshot={snapshot} selected={node.id} onSelect={(n) => (setPicked(n), setDetails(true))} />
        </Panel>
        {details ? (
          <Panel className="max-h-[480px] overflow-auto">
            <NodeDetail snapshot={snapshot} node={node} />
          </Panel>
        ) : null}
      </div>

      <Panel>
        <div className="border-b border-line px-3 py-2">
          <Tabs value={tab} options={TABS} onChange={setTab} />
        </div>
        {tab === 'timeline' ? <Timeline executionId={executionId} lastSeq={snapshot.last_seq} /> : null}
        {tab === 'response' ? (
          response ? (
            <div className="max-w-3xl p-4">
              <Markdown>{response}</Markdown>
            </div>
          ) : (
            <Empty title={running ? 'Still running' : 'No response was produced'} />
          )
        ) : null}
        {tab === 'logs' ? (
          snapshot.logs.length ? (
            <div className="p-4">
              <Logs logs={snapshot.logs} />
            </div>
          ) : (
            <Empty title="No logs" />
          )
        ) : null}
        {tab === 'sources' ? (
          result?.sources?.length ? (
            <div className="p-4">
              <Sources sources={result.sources} />
            </div>
          ) : (
            <Empty title="No sources">This run did not use web search, or has not finished.</Empty>
          )
        ) : null}
        {tab === 'errors' ? (
          errors.length ? (
            <ul className="space-y-2 p-4">
              {errors.map((e, i) => (
                <li key={i}>
                  <span className="font-semibold">{e.where}</span> <span className="text-bad">{e.text}</span>
                </li>
              ))}
            </ul>
          ) : (
            <Empty title="No errors" />
          )
        ) : null}
        {tab === 'data' ? (
          <div className="grid gap-4 p-4 md:grid-cols-2">
            <div>
              <h4 className="mb-1 font-semibold">Approved query</h4>
              <Code>{snapshot.query ?? 'Not available'}</Code>
            </div>
            <div>
              <h4 className="mb-1 font-semibold">Result</h4>
              <Code>{snapshot.result ? formatPayload(snapshot.result) : 'Not available'}</Code>
            </div>
          </div>
        ) : null}
      </Panel>
    </div>
  );
}
