'use client';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import Link from 'next/link';
import { useEffect, useState } from 'react';

import { runRecord, usageLine } from '@/services/runRecord';
import type { AgentRunResult, AgentsRequest } from '@/types/agents';

import { Area, Input, Labelled, Problem, Select } from '~/components/form';
import { WorkflowGraph } from '~/components/graph';
import { Markdown, Sources } from '~/components/markdown';
import { Button, Empty, ErrorNote, Panel, Status } from '~/components/ui';
import { api } from '~/lib/api';
import { formatCount, formatDateTime, formatDuration, titleCase } from '~/lib/format';
import { diffLines, lab, TASK_TYPES, type AgentName, type PromptRun, type RunOptions } from '~/lib/lab';
import { useLiveExecution } from '~/lib/live';

const SELECTABLE: AgentName[] = ['search', 'research', 'analysis'];

export default function Playground() {
  const client = useQueryClient();
  const prompts = useQuery({ queryKey: ['prompts'], queryFn: lab.prompts });
  const registry = useQuery({ queryKey: ['agent-registry'], queryFn: api.agents });
  const [promptId, setPromptId] = useState('');
  const [versionId, setVersionId] = useState('');
  const [name, setName] = useState('');
  const [text, setText] = useState('');
  const [task, setTask] = useState('auto');
  const [agents, setAgents] = useState<AgentName[]>([]);
  const [model, setModel] = useState('');
  const [depth, setDepth] = useState('');
  const [maxSources, setMaxSources] = useState('');
  const [started, setStarted] = useState<string[]>([]);
  const [problem, setProblem] = useState<{ error: unknown; retry: () => void } | null>(null);
  const [busy, setBusy] = useState(false);

  const prompt = prompts.data?.prompts.find((p) => p.id === promptId);
  const version = prompt?.versions.find((v) => v.id === versionId);
  const models = [...new Set((registry.data?.agents ?? []).flatMap((a) => a.models))];
  const provider = (registry.data?.agents ?? []).find((a) => a.id === 'writing')?.provider;

  const options = (): RunOptions => ({
    ...(task === 'auto' ? {} : { agents: [...agents, 'writing', 'quality'] }),
    ...(model ? { model } : {}),
    ...(depth ? { search_depth: depth as 'basic' | 'advanced' } : {}),
    ...(maxSources ? { max_sources: Number(maxSources) } : {}),
  });

  const chooseTask = (key: string) => {
    setTask(key);
    setAgents((TASK_TYPES.find((t) => t.key === key)?.agents ?? []).filter((a) => SELECTABLE.includes(a)));
  };
  const load = (nextPrompt: string, nextVersion?: string) => {
    const p = prompts.data?.prompts.find((x) => x.id === nextPrompt);
    const v = p?.versions.find((x) => x.id === nextVersion) ?? p?.versions.at(-1);
    setPromptId(nextPrompt);
    setVersionId(v?.id ?? '');
    setProblem(null);
    if (!p || !v) {
      setName('');
      return;
    }
    setName(p.name);
    setText(v.text);
    const chosen = (v.config.agents ?? []).filter((a) => SELECTABLE.includes(a));
    const match = TASK_TYPES.find((t) => t.agents && t.agents.filter((a) => SELECTABLE.includes(a)).join() === chosen.join());
    setTask(v.config.agents ? (match?.key ?? 'writing') : 'auto');
    setAgents(chosen);
    setModel(v.config.model ?? '');
    setDepth(v.config.search_depth ?? '');
    setMaxSources(v.config.max_sources ? String(v.config.max_sources) : '');
  };

  const attempt = async (action: (ack: boolean) => Promise<void>, ack = false) => {
    setBusy(true);
    setProblem(null);
    try {
      await action(ack);
    } catch (error) {
      setProblem({ error, retry: () => void attempt(action, true) });
    } finally {
      setBusy(false);
    }
  };

  const save = (asNew: boolean) =>
    void attempt(async (privacy_ack) => {
      const body = { text, config: options(), privacy_ack };
      const saved = asNew || !prompt ? await lab.createPrompt({ ...body, name: name.trim() || text.slice(0, 60) }) : await lab.addVersion(prompt.id, body);
      await client.invalidateQueries({ queryKey: ['prompts'] });
      setPromptId(saved.id);
      setVersionId(saved.versions.at(-1)!.id);
      setName(saved.name);
    });

  const start = async (query: string, config: RunOptions, linked: string | undefined, privacy_ack: boolean) => {
    // Saved options come back with explicit nulls; the request leaves those out.
    const chosen = Object.fromEntries(Object.entries(config).filter(([, v]) => v != null)) as Omit<AgentsRequest, 'query' | 'privacy_ack'>;
    return (await api.startExecution({ workflow: 'agents', agents: { ...chosen, query, privacy_ack, origin: 'playground', prompt_version_id: linked } })).execution_id;
  };

  // A run is linked to a version only when the editor still holds exactly that version's text.
  const linked = version && version.text === text ? version.id : undefined;
  const run = () => void attempt(async (ack) => setStarted([await start(text, options(), linked, ack)]));
  const runVersions = (ids: string[]) =>
    void attempt(async (ack) => {
      const next: string[] = [];
      for (const v of prompt!.versions.filter((x) => ids.includes(x.id))) {
        next.push(await start(v.text, v.config, v.id, ack));
        setStarted([...next]);
      }
    });

  return (
    <div className="space-y-4">
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <Panel title="Prompt">
          <div className="space-y-3 p-4">
            <div className="grid gap-3 sm:grid-cols-3">
              <Labelled label="Saved prompt">
                <Select value={promptId} onChange={(e) => load(e.target.value)}>
                  <option value="">New prompt</option>
                  {prompts.data?.prompts.map((p) => (
                    <option key={p.id} value={p.id}>{p.name}</option>
                  ))}
                </Select>
              </Labelled>
              <Labelled label="Version">
                <Select value={versionId} disabled={!prompt} onChange={(e) => load(promptId, e.target.value)}>
                  {prompt ? prompt.versions.map((v) => <option key={v.id} value={v.id}>Version {v.version} · {formatDateTime(v.created_at)}</option>) : <option value="">—</option>}
                </Select>
              </Labelled>
              <Labelled label="Name">
                <Input value={name} maxLength={100} disabled={!!prompt} onChange={(e) => setName(e.target.value)} />
              </Labelled>
            </div>
            <Labelled label="Prompt text">
              <Area rows={9} value={text} maxLength={20000} onChange={(e) => setText(e.target.value)} />
            </Labelled>
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="primary" disabled={busy || !text.trim()} onClick={run}>Run</Button>
              <Button disabled={busy || !text.trim()} onClick={() => save(true)}>Save as new prompt</Button>
              <Button disabled={busy || !prompt || !text.trim()} onClick={() => save(false)}>Save new version</Button>
              <span className="text-xs text-muted">
                {linked ? `This run will be recorded under version ${version!.version}.` : 'Unsaved text: the run is stored but not linked to a version.'} Running uses real provider calls.
              </span>
            </div>
            {prompts.error ? <ErrorNote error={prompts.error} /> : null}
            {problem ? <Problem error={problem.error} onConfirm={problem.retry} /> : null}
          </div>
        </Panel>
        <Panel title="Execution settings">
          <div className="space-y-3 p-4">
            <Labelled label="Task type">
              <Select value={task} onChange={(e) => chooseTask(e.target.value)}>
                {TASK_TYPES.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
              </Select>
            </Labelled>
            <fieldset disabled={task === 'auto'} className="space-y-1 disabled:opacity-60">
              <legend className="text-xs font-semibold text-muted">Agents</legend>
              {SELECTABLE.map((a) => (
                <label key={a} className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={agents.includes(a)}
                    onChange={(e) => setAgents(SELECTABLE.filter((x) => (x === a ? e.target.checked : agents.includes(x))))}
                  />
                  {titleCase(a)}{a === 'research' ? ' (brings Search with it)' : ''}
                </label>
              ))}
              <p className="text-xs text-muted">Writing and Quality always run.</p>
            </fieldset>
            <Labelled label={`Model${provider ? ` (provider: ${provider})` : ''}`}>
              <Select value={model} onChange={(e) => setModel(e.target.value)}>
                <option value="">Chosen by the server</option>
                {models.map((m) => <option key={m} value={m}>{m}</option>)}
              </Select>
            </Labelled>
            <div className="grid grid-cols-2 gap-3">
              <Labelled label="Search depth">
                <Select value={depth} onChange={(e) => setDepth(e.target.value)}>
                  <option value="">Default</option>
                  <option value="basic">Basic</option>
                  <option value="advanced">Advanced</option>
                </Select>
              </Labelled>
              <Labelled label="Max sources">
                <Input type="number" min={1} max={10} value={maxSources} onChange={(e) => setMaxSources(e.target.value)} />
              </Labelled>
            </div>
          </div>
        </Panel>
      </div>
      {started.map((id) => (
        <LiveRun key={id} executionId={id} onDone={() => void client.invalidateQueries({ queryKey: ['prompt-runs'] })} />
      ))}
      {prompt ? <Comparison promptId={prompt.id} versions={prompt.versions} busy={busy} onRun={runVersions} /> : null}
    </div>
  );
}

function LiveRun({ executionId, onDone }: { executionId: string; onDone: () => void }) {
  const { snapshot, error } = useLiveExecution(executionId);
  const [selected, setSelected] = useState<string | null>(null);
  const [cancelError, setCancelError] = useState<unknown>(null);
  const finished = !!snapshot && !['pending', 'running'].includes(snapshot.status);
  useEffect(() => {
    if (finished) onDone();
    // onDone only refreshes the list; run it once when the run ends
  }, [finished]);
  if (!snapshot) return error ? <ErrorNote error={error.message} /> : <Panel title="Run"><Empty title="Starting…" /></Panel>;
  const result = snapshot.result as unknown as AgentRunResult | null;
  const record = runRecord(snapshot);
  return (
    <Panel
      title="This run"
      action={
        <span className="flex items-center gap-3">
          <Link className="text-accent" href={`/executions/${executionId}`}>Open trace</Link>
          {finished ? null : <Button variant="danger" onClick={() => api.cancel(executionId).catch(setCancelError)}>Cancel</Button>}
        </span>
      }>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2 text-muted">
        <Status value={snapshot.status} />
        <span>Duration {formatDuration(snapshot.duration_ms)}</span>
        <span>Tokens {finished ? usageLine(snapshot.usage) : 'counted at the end'}</span>
        {record.quality ? <span>Quality agent (model-assisted): {record.quality}</span> : null}
      </div>
      {cancelError ? <ErrorNote error={cancelError} /> : null}
      <div className="h-72 border-y border-line">
        <WorkflowGraph snapshot={snapshot} selected={selected} onSelect={setSelected} />
      </div>
      {snapshot.error ? <ErrorNote error={snapshot.error.message} /> : null}
      {result?.response ? <div className="max-w-3xl p-4"><Markdown>{result.response}</Markdown></div> : null}
      {result?.sources?.length ? <div className="border-t border-line p-4"><Sources sources={result.sources} /></div> : null}
    </Panel>
  );
}

function Comparison({ promptId, versions, busy, onRun }: { promptId: string; versions: { id: string; version: number }[]; busy: boolean; onRun: (ids: string[]) => void }) {
  const q = useQuery({
    queryKey: ['prompt-runs', promptId],
    queryFn: () => lab.promptRuns(promptId),
    refetchInterval: (query) => (query.state.data?.runs.some((r) => r.status === 'running') ? 3000 : 15_000),
  });
  const [picked, setPicked] = useState<string[]>([]);
  const [first, setFirst] = useState('');
  const [second, setSecond] = useState('');
  const runs = q.data?.runs ?? [];
  // Newest first in the list, so compare the older one on the left.
  const compared = runs.filter((r) => picked.includes(r.execution_id)).reverse();
  const toggle = (id: string) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p.slice(-1), id]));

  return (
    <>
      <Panel title="Runs of this prompt">
        {versions.length > 1 ? (
          <div className="flex flex-wrap items-end gap-3 border-b border-line px-4 py-3">
            <Labelled label="First version">
              <Select value={first} onChange={(e) => setFirst(e.target.value)}>
                <option value="">Choose…</option>
                {versions.map((v) => <option key={v.id} value={v.id}>Version {v.version}</option>)}
              </Select>
            </Labelled>
            <Labelled label="Second version">
              <Select value={second} onChange={(e) => setSecond(e.target.value)}>
                <option value="">Choose…</option>
                {versions.map((v) => <option key={v.id} value={v.id}>Version {v.version}</option>)}
              </Select>
            </Labelled>
            <Button disabled={busy || !first || !second || first === second} onClick={() => onRun([first, second])}>Run both (two real runs)</Button>
          </div>
        ) : null}
        {q.error ? <ErrorNote error={q.error} /> : null}
        {runs.length ? (
          <div className="overflow-x-auto">
            <table className="data">
              <thead>
                <tr>
                  <th>Compare</th><th>Version</th><th>Status</th><th>When</th><th>Quality agent</th>
                  <th className="num">Duration</th><th className="num">Tokens</th><th className="num">Sources</th><th />
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.execution_id}>
                    <td><input type="checkbox" aria-label={`Compare run of version ${r.version}`} checked={picked.includes(r.execution_id)} onChange={() => toggle(r.execution_id)} /></td>
                    <td>{r.version}</td>
                    <td><Status value={r.status} /></td>
                    <td className="whitespace-nowrap">{formatDateTime(r.created_at)}</td>
                    <td>{r.quality_status ? titleCase(r.quality_status) : '—'}</td>
                    <td className="num">{formatDuration(r.duration_ms)}</td>
                    <td className="num">{r.usage?.total_tokens == null ? 'Unavailable' : formatCount(r.usage.total_tokens)}</td>
                    <td className="num">{r.source_count}</td>
                    <td><Link className="text-accent" href={`/executions/${r.execution_id}`}>Trace</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty title="No runs yet">Run a saved version to record it here.</Empty>
        )}
      </Panel>
      {compared.length === 2 ? <Difference a={compared[0]} b={compared[1]} /> : null}
    </>
  );
}

function Difference({ a, b }: { a: PromptRun; b: PromptRun }) {
  const rows: [string, (r: PromptRun) => string][] = [
    ['Version', (r) => String(r.version)],
    ['Models', (r) => r.models.join(', ') || 'Unavailable'],
    ['Agents', (r) => r.agents.map(titleCase).join(', ')],
    ['Quality agent verdict', (r) => (r.quality_status ? titleCase(r.quality_status) : 'Unavailable')],
    ['Revisions', (r) => (r.revisions == null ? '—' : String(r.revisions))],
    ['Duration', (r) => formatDuration(r.duration_ms)],
    ['Total tokens', (r) => (r.usage?.total_tokens == null ? 'Unavailable' : formatCount(r.usage.total_tokens))],
    ['Sources', (r) => String(r.source_count)],
  ];
  return (
    <Panel title="Comparison (older run is A)">
      <table className="data">
        <thead><tr><th>Measure</th><th>Run A</th><th>Run B</th></tr></thead>
        <tbody>
          {rows.map(([label, value]) => <tr key={label}><td>{label}</td><td>{value(a)}</td><td>{value(b)}</td></tr>)}
        </tbody>
      </table>
      <div className="border-t border-line p-4">
        <p className="mb-2 text-xs text-muted">Output differences by line: − only in A, + only in B.</p>
        <div className="max-h-96 overflow-auto whitespace-pre-wrap rounded-md bg-subtle p-3 font-mono text-xs">
          {diffLines(a.response ?? '', b.response ?? '').map((line, i) => (
            <div key={i} className={line.kind === 'removed' ? 'text-bad' : line.kind === 'added' ? 'text-ok' : ''}>
              {line.kind === 'removed' ? '− ' : line.kind === 'added' ? '+ ' : '  '}{line.text}
            </div>
          ))}
        </div>
      </div>
    </Panel>
  );
}
