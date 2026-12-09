/** Spoken and written answers about an execution. Every sentence is built from the snapshot, the execution list or an
 *  evaluation result the server returned; anything it did not report is said to be unavailable. */
import { AGENT_NAMES } from '@/services/agentView';
import type { AgentId, AgentRunResult } from '@/types/agents';
import type { ExecutionNode, ExecutionSnapshot, ExecutionSummary } from '@/types/execution';

import type { EvalResult } from './lab';

const seconds = (ms: number | null | undefined) => (ms == null ? 'an unavailable duration' : ms < 1000 ? `${Math.round(ms)} milliseconds` : `${(ms / 1000).toFixed(1)} seconds`);
const list = (items: string[]) => (items.length <= 1 ? (items[0] ?? '') : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`);
const resultOf = (s: ExecutionSnapshot) => s.result as unknown as AgentRunResult | null;
const agentNodes = (s: ExecutionSnapshot) => s.nodes.filter((n) => n.agent_id);
const tokens = (n: number | null | undefined) => (n == null ? 'unavailable' : String(n));
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;
const label = (s: ExecutionSnapshot) => (s.query ? `"${s.query.slice(0, 60)}${s.query.length > 60 ? '…' : ''}"` : 'that execution');

export function speakable(markdown: string, max = 1500): string {
  const plain = markdown
    .replace(/```[\s\S]*?```/g, ' code block omitted. ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/\[\d+\]/g, '')
    .replace(/^[#>\-*+\s]+/gm, '')
    .replace(/[*_|~]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  return plain.length > max ? `${plain.slice(0, max).replace(/\s\S*$/, '')}… The full answer is on screen.` : plain;
}

export function describeSteps(s: ExecutionSnapshot): string {
  const parts = s.nodes.map((n) => `${n.name}, ${n.status}${n.duration_ms != null ? ` in ${seconds(n.duration_ms)}` : ''}`);
  return `${plural(s.nodes.length, 'step')} for ${label(s)}: ${parts.join('; ')}.`;
}

export function describeStatus(s: ExecutionSnapshot): string {
  const running = s.nodes.filter((n) => n.status === 'running').map((n) => n.name);
  const done = s.nodes.filter((n) => n.status === 'completed').length;
  if (s.status === 'running' || s.status === 'pending') {
    return running.length
      ? `${list(running)} ${running.length > 1 ? 'are' : 'is'} running now. ${done} of ${s.nodes.length} steps are finished.`
      : `The execution is ${s.status}. ${done} of ${s.nodes.length} steps are finished.`;
  }
  return `Nothing is running. The latest execution ${s.status === 'completed' ? 'completed' : s.status} after ${s.completed_at ? seconds(s.duration_ms) : 'an unavailable time'}.`;
}

export function describeSlowest(s: ExecutionSnapshot): string {
  const timed = agentNodes(s).filter((n) => n.duration_ms != null);
  if (!timed.length) return 'No agent in this execution has a recorded duration yet.';
  const top = timed.reduce((a, b) => (b.duration_ms! > a.duration_ms! ? b : a));
  return `${top.name} took the longest, ${seconds(top.duration_ms)}, of ${seconds(s.duration_ms)} in total.`;
}

export function describeDuration(s: ExecutionSnapshot): string {
  return s.completed_at && s.duration_ms != null ? `${label(s)} took ${seconds(s.duration_ms)}.` : 'It has not finished, so there is no total duration yet.';
}

export function describeTokens(s: ExecutionSnapshot): string {
  const u = s.usage ?? resultOf(s)?.usage ?? null;
  const per = agentNodes(s)
    .filter((n) => n.usage?.total_tokens != null)
    .map((n) => `${n.name} ${n.usage!.total_tokens}`);
  if (u?.total_tokens == null) return per.length ? `The provider has not reported a total yet. By step: ${per.join(', ')}.` : 'Token usage is unavailable for this execution.';
  return `${u.total_tokens} tokens in total: ${tokens(u.input_tokens)} in and ${tokens(u.output_tokens)} out, as reported by the provider.${per.length ? ` By agent: ${per.join(', ')}.` : ''}`;
}

export function describeSources(s: ExecutionSnapshot): string {
  const sources = resultOf(s)?.sources ?? [];
  if (!sources.length) return 'This execution found no web sources.';
  return `${plural(sources.length, 'source')} found: ${sources.slice(0, 5).map((x) => `${x.title} from ${x.domain}`).join('; ')}${sources.length > 5 ? `; and ${sources.length - 5} more` : ''}.`;
}

export function describeQuality(s: ExecutionSnapshot): string {
  const q = resultOf(s)?.quality;
  if (!q) return s.status === 'completed' ? 'This execution has no quality review recorded.' : 'There is no quality result because the execution has not completed.';
  const revisions = q.revisions ? ` after ${plural(q.revisions, 'revision')}` : '';
  if (q.status === 'approved') return `Yes. The Quality Agent approved the response${revisions}.`;
  if (q.status === 'rejected') return `No. The Quality Agent still had objections${revisions}.${q.review?.summary ? ` ${q.review.summary}` : ''}`;
  return 'The response was not reviewed, so it is unverified.';
}

export function describeErrors(s: ExecutionSnapshot): string {
  const nodeErrors = s.nodes.filter((n) => n.error).map((n) => `${n.name}: ${n.error!.message}`);
  if (!s.error && !nodeErrors.length) return s.status === 'failed' ? 'It failed, but the server recorded no error message.' : `No errors were recorded; it ${s.status === 'completed' ? 'completed' : s.status}.`;
  return `${s.error ? `The execution failed with ${s.error.code}: ${s.error.message}. ` : ''}${nodeErrors.length ? `Step errors: ${nodeErrors.join('; ')}.` : ''}`.trim();
}

export function describeResult(s: ExecutionSnapshot): string | null {
  return resultOf(s)?.response ?? null;
}

export function describeAgent(s: ExecutionSnapshot, agent: AgentId): string {
  const node: ExecutionNode | undefined = s.nodes.find((n) => n.agent_id === agent);
  const name = node?.name ?? `${AGENT_NAMES[agent]} Agent`;
  if (!node) return `The ${name} was not part of this execution. Agents that ran: ${list(agentNodes(s).map((n) => n.name)) || 'none'}.`;
  const out = typeof node.output?.result === 'string' ? node.output.result : null;
  const parts = [`${name} ${node.status}${node.duration_ms != null ? ` in ${seconds(node.duration_ms)}` : ''}.`, node.description];
  if (node.usage?.total_tokens != null) parts.push(`It used ${node.usage.total_tokens} tokens.`);
  if (node.error) parts.push(`It failed: ${node.error.message}.`);
  else if (agent === 'search' && Array.isArray(node.output?.source_references)) parts.push(`It retrieved ${plural((node.output!.source_references as unknown[]).length, 'source')}.`);
  if (out) parts.push(`Its output begins: ${speakable(out, 400)}`);
  else if (!node.error) parts.push('It has no output recorded yet.');
  return parts.join(' ');
}

const sameDay = (iso: string, now: Date) => {
  const d = new Date(iso);
  return d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
};

export function summarizeToday(all: ExecutionSummary[], now = new Date()): string {
  const today = all.filter((e) => sameDay(e.created_at, now));
  if (!today.length) return 'There are no executions recorded today.';
  const by = (status: string) => today.filter((e) => e.status === status).length;
  const known = today.map((e) => e.usage?.total_tokens).filter((n): n is number => n != null);
  const timed = today.map((e) => e.duration_ms).filter((n): n is number => n != null);
  const bits = [`${plural(today.length, 'execution')} today: ${by('completed')} completed, ${by('failed')} failed, ${by('cancelled')} cancelled, ${by('running') + by('pending')} still running.`];
  if (timed.length) bits.push(`Average duration ${seconds(timed.reduce((a, b) => a + b, 0) / timed.length)}.`);
  bits.push(known.length ? `${known.reduce((a, b) => a + b, 0)} tokens reported across ${plural(known.length, 'execution')}.` : 'No token usage was reported.');
  return bits.join(' ');
}

export function describeEvaluation(r: EvalResult): string {
  const bits = [`Evaluation of ${r.question ? `"${r.question.slice(0, 60)}"` : 'the execution'}.`];
  if (r.status !== 'completed') return `${bits[0]} The execution ${r.status}, so there was no answer to evaluate.`;
  bits.push(`Quality Agent status: ${r.quality_agent_status ?? 'unavailable'}.`);
  bits.push(`${r.source_count} sources${r.cited_source_count != null ? `, ${r.cited_source_count} cited` : ''}${r.invalid_citations ? `, ${r.invalid_citations} invalid citations removed` : ''}.`);
  if (r.duration_ms != null) bits.push(`Duration ${seconds(r.duration_ms)}.`);
  if (r.judgement) {
    const j = r.judgement;
    const scores = ([['relevance', j.relevance], ['factual consistency', j.factual_consistency], ['completeness', j.completeness], ['citation quality', j.citation_quality]] as const)
      .map(([k, v]) => `${k} ${v ?? 'not judged'}`);
    bits.push(`A model judged it from 1 to 5: ${scores.join(', ')}. This is an opinion, not a measure of accuracy.${j.rationale ? ` ${j.rationale}` : ''}`);
  } else if (r.judgement_error) bits.push(r.judgement_error);
  else bits.push('No model judgement was run.');
  return bits.join(' ');
}
