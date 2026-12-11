'use client';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import { ASPECTS, RunResults, score } from '~/components/eval-results';
import { Area, Input, Labelled, Problem, Select } from '~/components/form';
import { Button, Empty, ErrorNote, Panel, Skeleton, Status } from '~/components/ui';
import { formatCount, formatDateTime, formatDuration } from '~/lib/format';
import { lab, percent, TASK_TYPES, type Dataset, type EvalCase } from '~/lib/lab';

export default function Evaluations() {
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: lab.datasets });
  const [picked, setPicked] = useState('');
  const [creating, setCreating] = useState(false);
  if (datasets.error && !datasets.data) return <ErrorNote error={datasets.error} onRetry={() => void datasets.refetch()} />;
  if (!datasets.data) return <Skeleton rows={8} />;
  const list = datasets.data.datasets;
  const dataset = list.find((d) => d.id === picked) ?? list[0];
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <Labelled label="Dataset">
          <Select value={dataset?.id ?? ''} onChange={(e) => (setPicked(e.target.value), setCreating(false))} disabled={!list.length}>
            {list.length ? list.map((d) => <option key={d.id} value={d.id}>{d.name} ({d.cases.length} questions)</option>) : <option value="">None yet</option>}
          </Select>
        </Labelled>
        {list.length ? <Button onClick={() => setCreating((v) => !v)}>{creating ? 'Close' : 'New dataset'}</Button> : null}
      </div>
      {creating || !list.length ? <NewDataset onCreated={(id) => (setPicked(id), setCreating(false))} /> : null}
      {dataset && !creating ? <Runs key={dataset.id} dataset={dataset} /> : null}
    </div>
  );
}

const emptyCase = { question: '', expected: '', phrases: '' };

function NewDataset({ onCreated }: { onCreated: (id: string) => void }) {
  const client = useQueryClient();
  const [name, setName] = useState('');
  const [cases, setCases] = useState([emptyCase]);
  const [error, setError] = useState<unknown>(null);
  const update = (i: number, key: keyof typeof emptyCase, value: string) => setCases(cases.map((c, j) => (i === j ? { ...c, [key]: value } : c)));
  const ready = name.trim() && cases.every((c) => c.question.trim());
  const save = async (privacy_ack: boolean) => {
    setError(null);
    const body: EvalCase[] = cases.map((c) => ({ question: c.question.trim(), expected: c.expected.trim(), must_include: c.phrases.split('\n').map((p) => p.trim()).filter(Boolean) }));
    try {
      const saved = await lab.createDataset({ name: name.trim(), cases: body, privacy_ack });
      await client.invalidateQueries({ queryKey: ['datasets'] });
      onCreated(saved.id);
    } catch (e) {
      setError(e);
    }
  };
  return (
    <Panel title="New dataset">
      <div className="space-y-4 p-4">
        <Labelled label="Name"><Input value={name} maxLength={100} onChange={(e) => setName(e.target.value)} /></Labelled>
        {cases.map((c, i) => (
          <fieldset key={i} className="grid gap-3 border-t border-line pt-3 lg:grid-cols-3">
            <legend className="text-xs font-semibold">Question {i + 1}</legend>
            <Labelled label="Question"><Area rows={3} value={c.question} onChange={(e) => update(i, 'question', e.target.value)} /></Labelled>
            <Labelled label="Expected answer (optional)"><Area rows={3} value={c.expected} onChange={(e) => update(i, 'expected', e.target.value)} /></Labelled>
            <Labelled label="Must include, one phrase per line (optional)"><Area rows={3} value={c.phrases} onChange={(e) => update(i, 'phrases', e.target.value)} /></Labelled>
          </fieldset>
        ))}
        <div className="flex flex-wrap gap-2">
          <Button disabled={cases.length >= 50} onClick={() => setCases([...cases, emptyCase])}>Add question</Button>
          <Button disabled={cases.length < 2} onClick={() => setCases(cases.slice(0, -1))}>Remove last</Button>
          <Button variant="primary" disabled={!ready} onClick={() => void save(false)}>Save dataset</Button>
        </div>
        <Problem error={error} onConfirm={() => void save(true)} />
      </div>
    </Panel>
  );
}

function Runs({ dataset }: { dataset: Dataset }) {
  const client = useQueryClient();
  const q = useQuery({
    queryKey: ['eval-runs', dataset.id],
    queryFn: () => lab.runs(dataset.id),
    refetchInterval: (query) => (query.state.data?.runs.some((r) => r.status === 'running') ? 3000 : false),
  });
  const [label, setLabel] = useState('');
  const [task, setTask] = useState('auto');
  const [assisted, setAssisted] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [open, setOpen] = useState('');
  const runs = q.data?.runs ?? [];
  const running = runs.find((r) => r.status === 'running');
  const refresh = () => void client.invalidateQueries({ queryKey: ['eval-runs', dataset.id] });
  const start = async (privacy_ack = false) => {
    setConfirming(false);
    setError(null);
    try {
      const run = await lab.startRun(dataset.id, { label: label.trim() || `Run ${runs.length + 1}`, model_assisted: assisted, agents: TASK_TYPES.find((t) => t.key === task)?.agents, privacy_ack });
      setOpen(run.id);
      setLabel('');
      refresh();
    } catch (e) {
      setError(e);
    }
  };

  return (
    <>
      <Panel title="Run this dataset">
        <div className="flex flex-wrap items-end gap-3 p-4">
          <Labelled label="Run label"><Input value={label} maxLength={100} placeholder={`Run ${runs.length + 1}`} onChange={(e) => setLabel(e.target.value)} /></Labelled>
          <Labelled label="Task type">
            <Select value={task} onChange={(e) => setTask(e.target.value)}>
              {TASK_TYPES.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
            </Select>
          </Labelled>
          <label className="flex items-center gap-2 py-1.5">
            <input type="checkbox" checked={assisted} onChange={(e) => setAssisted(e.target.checked)} />
            Also ask a model to judge each answer
          </label>
          {confirming ? (
            <>
              <Button variant="primary" onClick={() => void start()}>Confirm: run {dataset.cases.length} questions</Button>
              <Button onClick={() => setConfirming(false)}>Back</Button>
            </>
          ) : (
            <Button variant="primary" disabled={!!running} onClick={() => setConfirming(true)}>Run evaluation</Button>
          )}
          {running ? <Button variant="danger" onClick={() => void lab.cancelRun(running.id).then(refresh, setError)}>Cancel running evaluation</Button> : null}
        </div>
        {confirming ? (
          <p className="px-4 pb-3 text-warn">
            Each question is a full agent run with real provider calls (several model calls, and web search when needed){assisted ? ', plus one judging call each' : ''}. This uses your provider quota and may cost money.
          </p>
        ) : null}
        {error ? <div className="px-4 pb-3"><Problem error={error} onConfirm={() => void start(true)} /></div> : null}
      </Panel>

      <Panel title="Runs compared">
        {q.error ? <ErrorNote error={q.error} /> : null}
        {runs.length ? (
          <div className="overflow-x-auto">
            <table className="data">
              <thead>
                <tr>
                  <th>Run</th><th>Status</th><th>Started</th><th className="num">Completed</th><th className="num">Required phrases</th>
                  <th className="num">Word overlap</th><th className="num">Avg duration</th><th className="num">Tokens</th>
                  <th>Model-assisted: relevance · consistency · completeness · citations</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id} className={r.id === open ? 'bg-subtle' : undefined}>
                    <td><button type="button" className="text-accent" onClick={() => setOpen(r.id)}>{r.label}</button></td>
                    <td>{r.status === 'interrupted' ? 'Interrupted' : <Status value={r.status} />}</td>
                    <td className="whitespace-nowrap">{formatDateTime(r.created_at)}</td>
                    <td className="num">{r.summary.completed} / {r.summary.total}</td>
                    <td className="num">{r.summary.cases_with_required_phrases ? `${r.summary.cases_passing_required_phrases} / ${r.summary.cases_with_required_phrases}` : '—'}</td>
                    <td className="num">{percent(r.summary.average_reference_term_overlap)}</td>
                    <td className="num">{formatDuration(r.summary.average_duration_ms)}</td>
                    <td className="num">{r.summary.total_tokens == null ? 'Unavailable' : formatCount(r.summary.total_tokens)}</td>
                    <td>{r.summary.judged ? ASPECTS.map(([key]) => score(r.summary.average_judgement[key])).join(' · ') : r.model_assisted ? 'None yet' : 'Not requested'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty title="No runs yet" />
        )}
        <p className="px-4 py-2 text-xs text-muted">
          Phrase checks, word overlap and citations are fixed rules. Word overlap is the share of the expected answer&apos;s words that appear in the reply, not
          correctness. Model-assisted scores are a model&apos;s opinion, not ground truth. Nothing here is an accuracy figure.
        </p>
      </Panel>
      {open ? <RunDetail key={open} runId={open} /> : null}
    </>
  );
}

function RunDetail({ runId }: { runId: string }) {
  const q = useQuery({
    queryKey: ['eval-run', runId],
    queryFn: () => lab.run(runId),
    refetchInterval: (query) => (query.state.data?.status === 'running' ? 3000 : false),
  });
  if (q.error) return <ErrorNote error={q.error} />;
  if (!q.data) return <Skeleton />;
  return <RunResults run={q.data} />;
}
