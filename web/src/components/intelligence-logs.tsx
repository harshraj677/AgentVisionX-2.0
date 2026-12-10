'use client';
/** Live Logs: the execution's own log lines as the WebSocket delivers them. Metadata only (the server never logs prompts,
 *  replies, reasoning or credentials). Stays mounted while hidden so filters, pause and scroll position are kept. */
import { Check, Copy, Download, Filter, Pause, Play, X } from 'lucide-react';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';

import type { FollowState } from '@/services/executionFollower';
import type { ExecutionLog, ExecutionSnapshot } from '@/types/execution';

import { formatTime } from '~/lib/format';
import { filterLogs, finished, LOG_FILTERS, logLines, logText, severity, type LogFilter, type Severity } from '~/lib/intelligence';

const BADGE: Record<Severity, string> = {
  INFO: 'border-accent/40 text-accent',
  STEP: 'border-accent/40 bg-accent-soft text-accent',
  MODEL: 'border-running/40 bg-running/5 text-running',
  SUCCESS: 'border-ok/40 bg-ok/10 text-ok',
  WARNING: 'border-warn/40 bg-warn/10 text-warn',
  ERROR: 'border-bad/40 bg-bad/10 text-bad',
};

const ICON_BUTTON = 'inline-flex size-6 items-center justify-center rounded-md text-muted hover:bg-subtle hover:text-ink disabled:opacity-40';

interface Props {
  snapshot: ExecutionSnapshot;
  connection: FollowState['connection'];
  step: string | null;
  onStep: (nodeId: string | null) => void;
  onOpenStep: () => void;
  visible: boolean;
}

export function LiveLogs({ snapshot, connection, step, onStep, onOpenStep, visible }: Props) {
  const [filter, setFilter] = useState<LogFilter>('all');
  const [autoScroll, setAutoScroll] = useState(true);
  const [timestamps, setTimestamps] = useState(true);
  const [paused, setPaused] = useState<{ id: string; logs: ExecutionLog[] } | null>(null);
  const [copied, setCopied] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const position = useRef(0);

  const frozen = paused?.id === snapshot.execution_id ? paused.logs : null;
  const shown = filterLogs(frozen ?? snapshot.logs, filter, step);
  const waiting = frozen ? snapshot.logs.length - frozen.length : 0;
  const running = !finished(snapshot);
  const live = running && connection === 'live';
  const state = frozen ? 'Paused' : live ? 'Live' : running ? (connection === 'polling' ? 'Polling' : connection === 'offline' ? 'Offline' : 'Connecting') : 'Complete';

  // A hidden element loses its scroll position in some browsers, so it is put back when shown again.
  useLayoutEffect(() => {
    const el = list.current;
    if (el && visible) el.scrollTop = autoScroll && !frozen ? el.scrollHeight : position.current;
  }, [visible, autoScroll, shown.length, frozen]);
  useEffect(() => {
    position.current = 0;
  }, [snapshot.execution_id]);

  const text = () => logLines(snapshot, shown, timestamps);
  const copy = () =>
    void navigator.clipboard?.writeText(text()).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  const download = () => {
    const url = URL.createObjectURL(new Blob([text()], { type: 'text/plain' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${snapshot.execution_id}.log`;
    a.click();
    URL.revokeObjectURL(url);
  };
  const stepName = snapshot.nodes.find((n) => n.id === step)?.name;

  return (
    <section aria-label="Live execution logs" className="@container flex h-full min-h-0 flex-col">
      <header className="flex flex-wrap items-center gap-x-1 gap-y-1 border-b border-line px-2.5 py-1.5">
        <h3 className="mr-0.5 whitespace-nowrap text-[13px] font-semibold">
          <span className="hidden @xl:inline">Live Execution </span>Logs
        </h3>
        <span data-testid="log-state" className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium ${live && !frozen ? 'bg-ok/10 text-ok' : 'bg-subtle text-muted'}`}>
          <span aria-hidden className={`size-1.5 rounded-full ${live && !frozen ? 'bg-ok' : 'bg-muted'}`} />
          {state}
        </span>
        <div role="group" aria-label="Log filter" className="ml-auto flex flex-wrap items-center rounded-md border border-line p-0.5">
          {LOG_FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              aria-pressed={filter === f.key}
              onClick={() => setFilter(f.key)}
              className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${filter === f.key ? 'bg-accent text-white dark:text-black' : 'text-muted hover:text-ink'}`}>
              {f.label}
            </button>
          ))}
        </div>
        <label className={`relative ${ICON_BUTTON} ${step ? 'text-accent' : ''}`} title="Filter by step">
          <Filter aria-hidden className="size-3.5" />
          <select aria-label="Filter by step" className="absolute inset-0 cursor-pointer opacity-0" value={step ?? ''} onChange={(e) => onStep(e.target.value || null)}>
            <option value="">All steps</option>
            {snapshot.nodes.map((n) => (
              <option key={n.id} value={n.id}>
                {n.name}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          className={ICON_BUTTON}
          aria-label={frozen ? 'Resume viewing' : 'Pause viewing'}
          title={frozen ? 'Resume viewing' : 'Pause viewing (the execution keeps running)'}
          onClick={() => setPaused(frozen ? null : { id: snapshot.execution_id, logs: snapshot.logs })}>
          {frozen ? <Play className="size-3.5" /> : <Pause className="size-3.5" />}
        </button>
        <button type="button" className={ICON_BUTTON} aria-label="Copy logs" title="Copy the shown logs" disabled={!shown.length} onClick={copy}>
          {copied ? <Check className="size-3.5 text-ok" /> : <Copy className="size-3.5" />}
        </button>
        <button type="button" className={ICON_BUTTON} aria-label="Download logs" title="Download the shown logs" disabled={!shown.length} onClick={download}>
          <Download className="size-3.5" />
        </button>
      </header>
      {step && stepName ? (
        <p className="flex flex-wrap items-center gap-2 border-b border-line bg-accent-soft px-3 py-1 text-xs">
          <span>
            Showing <span className="font-semibold">{stepName}</span> only
          </span>
          <button type="button" className="font-medium text-accent" onClick={onOpenStep}>
            Open step details
          </button>
          <button type="button" aria-label="Show all steps" className="ml-auto text-muted hover:text-ink" onClick={() => onStep(null)}>
            <X className="size-3.5" />
          </button>
        </p>
      ) : null}
      <div
        ref={list}
        data-testid="log-list"
        onScroll={(e) => {
          if (visible) position.current = e.currentTarget.scrollTop;
        }}
        className="min-h-0 flex-1 overflow-auto py-1 font-mono text-xs">
        {shown.length ? (
          <ul>
            {shown.map((l) => (
              <li key={l.id} className="flex items-start gap-3 px-3 py-[3px]">
                {timestamps ? <span className="shrink-0 tabular-nums text-muted">{formatTime(l.timestamp)}</span> : null}
                <span className={`w-16 shrink-0 rounded border text-center text-[10px] font-semibold leading-4 ${BADGE[severity(l)]}`}>{severity(l)}</span>
                <span className="min-w-0 break-words">{logText(snapshot, l)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="px-3 py-4 font-sans text-sm text-muted">{snapshot.logs.length ? 'No log lines match these filters.' : 'No log lines yet.'}</p>
        )}
      </div>
      <footer className="flex flex-wrap items-center gap-x-5 gap-y-1 border-t border-line px-3 py-1.5 text-xs">
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={autoScroll} onChange={(e) => setAutoScroll(e.target.checked)} className="accent-[var(--accent)]" />
          Auto-scroll
        </label>
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={timestamps} onChange={(e) => setTimestamps(e.target.checked)} className="accent-[var(--accent)]" />
          Show timestamps
        </label>
        {waiting > 0 ? <span className="text-warn">{waiting} new line(s) since paused</span> : null}
        <span className="ml-auto text-muted">
          {shown.length} of {snapshot.logs.length}
        </span>
      </footer>
    </section>
  );
}
