'use client';
/** Historical replay of one recorded run. Everything shown comes from the stored snapshot and events. */
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import { useEffect, useMemo, useState } from 'react';

import type { ExecutionEvent, ExecutionSnapshot } from '@/types/execution';

import { api } from '~/lib/api';
import { formatCount, formatDateTime, formatDuration, titleCase } from '~/lib/format';
import { buildReplay, delayBefore, offsetMs, positionOfStep, totalsOf } from '~/lib/replay';

import { WorkflowGraph } from './graph';
import { Markdown } from './markdown';
import { NodeDetail } from './trace';
import { Button, Empty, ErrorNote, Panel, Skeleton, Stats, Status } from './ui';

const SPEEDS = [0.5, 1, 2, 5, 10];

export function ReplayView({ executionId }: { executionId: string }) {
  const q = useQuery({
    queryKey: ['replay', executionId],
    queryFn: async () => {
      const snapshot = await api.execution(executionId);
      return { snapshot, events: (await api.events(executionId)).events };
    },
    // A finished record never changes; an unfinished one is checked until it ends.
    refetchInterval: (query) => (query.state.data && ['pending', 'running'].includes(query.state.data.snapshot.status) ? 3000 : false),
    staleTime: 60_000,
  });
  if (q.error && !q.data) return <ErrorNote error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <Skeleton rows={8} />;
  const { snapshot, events } = q.data;
  if (snapshot.status === 'running' || snapshot.status === 'pending') {
    return (
      <Panel>
        <Empty title="This run has not finished">
          Replay is for finished runs. <Link className="text-accent" href={`/executions/${executionId}`}>Watch it live</Link>.
        </Empty>
      </Panel>
    );
  }
  if (!events.length) return <Panel><Empty title="No events were recorded for this run" /></Panel>;
  return <Player final={snapshot} events={events} />;
}

export function Player({ final, events }: { final: ExecutionSnapshot; events: ExecutionEvent[] }) {
  const replay = useMemo(() => buildReplay(final, events), [final, events]);
  const end = replay.frames.length - 1;
  const [position, setPosition] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [picked, setPicked] = useState<string | null>(null);

  useEffect(() => {
    if (!playing) return;
    if (position >= end) {
      setPlaying(false);
      return;
    }
    const timer = setTimeout(() => setPosition((p) => Math.min(end, p + 1)), delayBefore(replay, position, speed));
    return () => clearTimeout(timer);
  }, [playing, position, speed, end, replay]);

  const frame = replay.frames[position];
  const event = replay.events[position - 1];
  const node = frame.nodes.find((n) => n.id === (picked ?? event?.node_id)) ?? frame.nodes.find((n) => n.status === 'running') ?? frame.nodes[0];
  const totals = totalsOf(final);
  const jump = (to: number) => {
    setPlaying(false);
    setPosition(Math.max(0, Math.min(end, to)));
  };
  const response = position === end ? (final.result as { response?: string; message?: { content: string }; answer?: string } | null) : null;
  const text = response?.response ?? response?.message?.content ?? response?.answer ?? null;

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-line bg-subtle px-4 py-2.5">
        <p className="font-semibold">Historical replay of the run from {formatDateTime(final.created_at)}</p>
        <p className="text-muted">Recorded events only. No model or search is called, and nothing is run again.</p>
      </div>
      <p className="font-medium">{final.query ?? 'Query not recorded (it did not pass the privacy check)'}</p>
      <Stats
        items={[
          { label: 'Recorded outcome', value: titleCase(final.status) },
          { label: 'Duration', value: formatDuration(final.duration_ms) },
          { label: 'Total tokens', value: final.usage?.total_tokens == null ? 'Unavailable' : formatCount(final.usage.total_tokens) },
          { label: 'Retries', value: totals.retries },
          { label: 'Quality revisions', value: totals.revisions },
          { label: 'Events', value: replay.events.length },
        ]}
      />
      {replay.complete ? null : <ErrorNote error="Part of the event record is missing; the replay stops where the record does." />}

      <Panel>
        <div className="flex flex-wrap items-center gap-2 px-4 py-3">
          <Button variant="primary" onClick={() => (position >= end ? (setPosition(0), setPlaying(true)) : setPlaying((p) => !p))}>
            {playing ? 'Pause' : position === 0 ? 'Play' : position >= end ? 'Play again' : 'Resume'}
          </Button>
          <Button onClick={() => jump(0)}>Restart</Button>
          <Button onClick={() => jump(position - 1)} disabled={position === 0} aria-label="Previous event">
            ‹ Back
          </Button>
          <Button onClick={() => jump(position + 1)} disabled={position >= end} aria-label="Next event">
            Next ›
          </Button>
          <label className="flex items-center gap-1.5 text-muted">
            Speed
            <select className="rounded-md border border-line bg-panel px-2 py-1" value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
              {SPEEDS.map((s) => (
                <option key={s} value={s}>{s}×</option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1.5 text-muted">
            Jump to step
            <select
              className="max-w-56 rounded-md border border-line bg-panel px-2 py-1"
              value=""
              onChange={(e) => (setPicked(e.target.value), jump(positionOfStep(replay, e.target.value)))}>
              <option value="" disabled>Choose…</option>
              {final.nodes.map((n) => (
                <option key={n.id} value={n.id}>{n.name}{/_rev\d+$/.test(n.id) ? ' (revision)' : ''}</option>
              ))}
            </select>
          </label>
        </div>
        <div className="px-4 pb-3">
          <input
            type="range"
            className="w-full"
            min={0}
            max={end}
            value={position}
            aria-label="Position in the recorded events"
            onChange={(e) => (setPicked(null), jump(Number(e.target.value)))}
          />
          <p role="status" className="text-xs text-muted">
            Event {position} of {end}
            {event ? ` · +${formatDuration(offsetMs(replay, position))} · ${event.event_type}${event.node_id ? ` · ${event.node_id}` : ''}` : ' · before the run started'}
            {' · waits longer than 3 s are shortened'}
          </p>
        </div>
      </Panel>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <Panel className="h-[460px] overflow-hidden">
          <WorkflowGraph snapshot={frame} selected={node.id} onSelect={setPicked} />
        </Panel>
        <Panel className="max-h-[460px] overflow-auto">
          <NodeDetail snapshot={frame} node={node} />
        </Panel>
      </div>

      <Panel title="Steps in order">
        <div className="overflow-x-auto">
          <table className="data">
            <thead>
              <tr>
                <th>Step</th>
                <th>Status at this point</th>
                <th>Started</th>
                <th className="num">Duration</th>
                <th className="num">Retries</th>
                <th className="num">Tokens</th>
              </tr>
            </thead>
            <tbody>
              {frame.nodes.map((n) => (
                <tr key={n.id} className={n.id === node.id ? 'bg-subtle' : undefined}>
                  <td>
                    <button type="button" className="text-accent" onClick={() => setPicked(n.id)}>
                      {n.name}{/_rev\d+$/.test(n.id) ? ' (revision)' : ''}
                    </button>
                  </td>
                  <td><Status value={n.status} /></td>
                  <td>{n.started_at ? formatDateTime(n.started_at) : '—'}</td>
                  <td className="num">{formatDuration(n.duration_ms)}</td>
                  <td className="num">{Math.max(0, n.attempts - 1)}</td>
                  <td className="num">{n.usage?.total_tokens == null ? '—' : formatCount(n.usage.total_tokens)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      {text ? (
        <Panel title="Recorded response">
          <div className="max-w-3xl p-4"><Markdown>{text}</Markdown></div>
        </Panel>
      ) : null}
    </div>
  );
}
