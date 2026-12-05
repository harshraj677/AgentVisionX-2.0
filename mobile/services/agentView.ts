/** Pure view models for the multi-agent screens (no React Native imports). Only server data; nothing is inferred. */
import { formatDuration } from '@/services/executionState';
import type { AgentId, AgentRunResult, AgentSource } from '@/types/agents';
import type { ExecutionNode, ExecutionSnapshot } from '@/types/execution';

export const AGENT_NAMES: Record<AgentId, string> = {
  search: 'Search',
  research: 'Research',
  analysis: 'Analysis',
  writing: 'Writing',
  quality: 'Quality',
};

const text = (v: unknown): string | null => (typeof v === 'string' && v ? v : null);

export const tokensLabel = (usage: { total_tokens: number | null } | null | undefined): string =>
  usage?.total_tokens != null ? `${usage.total_tokens} (provider-reported)` : 'Not available';

export function agentDetail(s: ExecutionSnapshot, node: ExecutionNode) {
  const input = node.input ?? {};
  const upstream = Array.isArray(input.upstream_agents) ? (input.upstream_agents as AgentId[]) : [];
  const output = node.output ?? {};
  return {
    inputQuery: text(input.query),
    inputSummary: node.input
      ? upstream.length
        ? `The query and results from: ${upstream.map((a) => AGENT_NAMES[a] ?? a).join(', ')}`
        : 'The query only'
      : null,
    outputSummary: text(output.result),
    sources: Array.isArray(output.source_references) ? (output.source_references as AgentSource[]) : [],
    duration: formatDuration(node.duration_ms),
    tokens: tokensLabel(node.usage),
    retries: Math.max(0, node.attempts - 1),
    logs: s.logs.filter((l) => l.node_id === node.id),
  };
}

const QUALITY_TEXT: Record<AgentRunResult['quality']['status'], string> = {
  approved: 'Approved by the Quality Agent',
  rejected: 'Not approved: the Quality Agent still had objections',
  unverified: 'Unverified: no quality review of this response',
};

export function runSummary(s: ExecutionSnapshot) {
  const result = s.status === 'completed' ? (s.result as unknown as AgentRunResult | null) : null;
  const names = (ids: AgentId[]) => ids.map((a) => AGENT_NAMES[a] ?? a).join(', ');
  const selected = s.orchestration?.selected_agents;
  return {
    query: s.query,
    selected: selected ? names(selected) : null,
    routingReason: s.orchestration?.routing.reasoning ?? null,
    usedFallbackRouting: s.orchestration?.routing.source === 'fallback',
    status: s.status,
    duration: s.completed_at ? formatDuration(s.duration_ms) : null,
    response: result?.response ?? null,
    sources: result?.sources ?? [],
    quality: result ? QUALITY_TEXT[result.quality.status] : null,
    qualityOk: result?.quality.status === 'approved',
    qualityNotes: result?.quality.review
      ? [...result.quality.review.unsupported_claims, ...result.quality.review.citation_issues, ...result.quality.review.missing_information]
      : [],
    revisions: result?.quality.revisions ?? 0,
    degraded: result?.degraded ? `Completed without: ${names(result.failed_agents)}` : null,
    tokens: result ? tokensLabel(result.usage) : null,
    models: result?.models ?? [],
  };
}
