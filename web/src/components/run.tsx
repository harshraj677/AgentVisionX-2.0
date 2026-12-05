'use client';
/** The pieces of one assistant turn: live progress, the expandable run summary and the reply. */
import { Check, ChevronDown, ChevronRight, Copy } from 'lucide-react';
import Link from 'next/link';
import { useState } from 'react';

import { runHeadline, runRecord, usageLine, type RunRecord } from '@/services/runRecord';

import { api } from '~/lib/api';
import type { ChatMessage } from '~/lib/chat';
import { formatDuration, titleCase } from '~/lib/format';
import { useLiveExecution } from '~/lib/live';

import { Markdown, Sources } from './markdown';
import { Button, Status } from './ui';

export function RunDetails({ run, executionId, live = false }: { run: RunRecord; executionId?: string; live?: boolean }) {
  const [open, setOpen] = useState(live);
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <div className="rounded-md border border-line bg-panel">
      <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)} className="flex w-full items-center gap-2 px-3 py-2 text-left">
        <Chevron aria-hidden className="size-4 shrink-0 text-muted" />
        <span className="min-w-0 flex-1 truncate">
          <span className="font-medium">{runHeadline(run)}</span>
          <span className="text-muted">
            {run.category ? ` · ${titleCase(run.category)}` : ''}
            {run.durationMs != null ? ` · ${formatDuration(run.durationMs)}` : ''}
          </span>
        </span>
      </button>
      {open ? (
        <div className="space-y-2 border-t border-line px-3 py-2">
          <table className="w-full text-sm">
            <tbody>
              {run.steps.map((s) => (
                <tr key={s.nodeId} className="align-top">
                  <td className="py-0.5 pr-3">{s.name}</td>
                  <td className="py-0.5 pr-3">
                    <Status value={s.status} />
                  </td>
                  <td className="py-0.5 pr-3 text-right tabular-nums text-muted">{s.durationMs != null ? formatDuration(s.durationMs) : ''}</td>
                  <td className="py-0.5 text-muted">
                    {s.status === 'completed' ? (s.agentId === 'search' ? 'no model tokens' : usageLine(s.usage)) : ''}
                    {s.retries ? <span className="text-warn"> retried {s.retries}×</span> : null}
                    {s.error ? <span className="text-bad"> {s.error}</span> : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {run.status === 'completed' ? (
            <p>
              <span className={run.qualityOk ? 'text-ok' : 'text-warn'}>Quality check: {run.quality}</span>
              <span className="text-muted">
                {run.revisions ? ` · ${run.revisions} revision(s)` : ''} · {usageLine(run.usage)} tokens
                {run.unreported ? ` · ${run.unreported} call(s) unreported` : ''}
              </span>
            </p>
          ) : null}
          {run.failedAgents.length ? <p className="text-warn">Completed without: {run.failedAgents.join(', ')}</p> : null}
          {executionId ? (
            <Link href={`/executions/${executionId}`} className="text-accent">
              Open full trace
            </Link>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function LiveRun({ executionId }: { executionId: string }) {
  const { snapshot, connection } = useLiveExecution(executionId);
  if (!snapshot) return <p role="status" className="text-muted">Starting…</p>;
  return (
    <div className="space-y-1">
      <RunDetails run={runRecord(snapshot)} executionId={executionId} live />
      <div className="flex items-center gap-3">
        {snapshot.status === 'running' ? (
          <Button variant="danger" onClick={() => void api.cancel(executionId).catch(() => {})}>
            Cancel
          </Button>
        ) : null}
        {connection === 'offline' ? <span className="text-bad">Connection lost; retrying</span> : null}
      </div>
    </div>
  );
}

export function Reply({ message }: { message: ChatMessage }) {
  const [copied, setCopied] = useState(false);
  const sources = message.run?.sources ?? [];
  const privacy = message.run?.responsePrivacy;
  const copy = () =>
    navigator.clipboard.writeText(message.content).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  return (
    <article className="space-y-2">
      {message.run ? <RunDetails run={message.run} executionId={message.executionId} /> : null}
      <Markdown>{message.content}</Markdown>
      {privacy && privacy.status !== 'clean' ? (
        <p role="alert" className="text-warn">
          Privacy check on this reply: {privacy.status} ({Object.keys(privacy.categories).join(', ')}).
        </p>
      ) : null}
      {sources.length ? (
        <details>
          <summary className="cursor-pointer text-muted">{sources.length} sources</summary>
          <div className="mt-2">
            <Sources sources={sources} />
          </div>
        </details>
      ) : null}
      <Button variant="ghost" className="-ml-3" onClick={() => void copy()}>
        {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
        {copied ? 'Copied' : 'Copy'}
      </Button>
    </article>
  );
}
