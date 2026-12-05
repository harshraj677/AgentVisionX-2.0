'use client';
/** One evaluation run's results. Fixed rules and model opinions are shown apart and labelled. */
import Link from 'next/link';

import { formatDuration, titleCase } from '~/lib/format';
import { percent, type EvalRun } from '~/lib/lab';

import { Markdown } from './markdown';
import { Empty, Panel, Status } from './ui';

export const ASPECTS = [
  ['relevance', 'Relevance'],
  ['factual_consistency', 'Factual consistency'],
  ['completeness', 'Completeness'],
  ['citation_quality', 'Citation quality'],
] as const;
export const score = (v: number | null | undefined) => (v == null ? '—' : `${Math.round(v * 10) / 10} / 5`);

export function RunResults({ run }: { run: EvalRun }) {
  const agents = Object.values(run.summary.agents);
  return (
    <>
      <Panel title={`Results: ${run.label} (${run.summary.done} of ${run.summary.total} done)`}>
        {run.results.length ? (
          <div className="divide-y divide-line">
            {run.results.map((r) => (
              <details key={r.position} className="px-4 py-3">
                <summary className="cursor-pointer">
                  <span className="mr-3 font-semibold">{r.position + 1}. {r.question}</span>
                  <Status value={r.status} />
                </summary>
                <div className="mt-3 grid gap-4 lg:grid-cols-2">
                  <div>
                    <h4 className="mb-1 font-semibold">Expected</h4>
                    <p className="whitespace-pre-wrap text-muted">{r.expected || 'No expected answer given.'}</p>
                  </div>
                  <div>
                    <h4 className="mb-1 font-semibold">Actual</h4>
                    {r.response ? <Markdown>{r.response}</Markdown> : <p className="text-bad">{r.error ?? 'No response.'}</p>}
                  </div>
                </div>
                <ul className="mt-3 text-muted">
                  <li>Required phrases: {r.must_include_total ? `${r.must_include_found ?? 0} of ${r.must_include_total} found${r.missing_phrases.length ? ` (missing: ${r.missing_phrases.join(', ')})` : ''}` : 'none set'}</li>
                  <li>Word overlap with expected: {percent(r.reference_term_overlap)}</li>
                  <li>Citations: {r.cited_source_count == null ? 'no web sources' : `${r.cited_source_count} of ${r.source_count} sources cited, ${r.invalid_citations} invalid removed`}</li>
                  <li>Quality agent (model-assisted): {r.quality_agent_status ? titleCase(r.quality_agent_status) : 'Unavailable'}</li>
                  <li>Agents: {r.agents.map(titleCase).join(', ') || '—'} · {formatDuration(r.duration_ms)} · tokens {r.total_tokens ?? 'unavailable'}</li>
                </ul>
                {r.judgement ? (
                  <div className="mt-2 rounded-md bg-subtle p-3">
                    <p className="font-semibold">Model-assisted judgement (not ground truth)</p>
                    <p>{ASPECTS.map(([key, name]) => `${name}: ${score(r.judgement![key])}`).join(' · ')}</p>
                    <p className="text-muted">{r.judgement.rationale}</p>
                  </div>
                ) : r.judgement_error ? (
                  <p className="mt-2 text-warn">{r.judgement_error}</p>
                ) : null}
                {r.execution_id ? <Link className="mt-2 inline-block text-accent" href={`/executions/${r.execution_id}`}>Open trace</Link> : null}
              </details>
            ))}
          </div>
        ) : (
          <Empty title={run.status === 'running' ? 'Waiting for the first result' : 'No results'} />
        )}
      </Panel>
      {agents.length ? (
        <Panel title="By agent in this run">
          <table className="data">
            <thead><tr><th>Agent</th><th className="num">Runs</th><th className="num">Failed</th><th className="num">Avg duration</th></tr></thead>
            <tbody>
              {agents.map((a) => (
                <tr key={a.name}><td>{a.name}</td><td className="num">{a.runs}</td><td className="num">{a.failed}</td><td className="num">{formatDuration(a.average_duration_ms)}</td></tr>
              ))}
            </tbody>
          </table>
        </Panel>
      ) : null}
    </>
  );
}
