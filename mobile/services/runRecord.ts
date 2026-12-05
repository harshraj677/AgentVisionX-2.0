/** What Chat shows about one agent run (pure, no React Native imports). Built only from the server's snapshot; the
 *  same record is drawn live and saved with the reply, so it survives the server forgetting the execution. */
import { AGENT_NAMES } from '@/services/agentView';
import type { AgentId, AgentRunResult, AgentSource } from '@/types/agents';
import type { ResponsePrivacy, Usage } from '@/types/chat';
import type { ExecutionNode, ExecutionSnapshot, NodeStatus } from '@/types/execution';

export interface RunStep {
  nodeId: string;
  agentId: AgentId | 'router';
  name: string;
  status: NodeStatus;
  durationMs: number | null;
  usage: Usage | null;
  /** Model calls of this step that reported no usage (failed, timed out or unreported). */
  unreported: number;
  retries: number;
  error: string | null;
}

export interface RunRecord {
  status: ExecutionSnapshot['status'];
  category: string | null;
  selected: string[];
  usedFallbackRouting: boolean;
  steps: RunStep[];
  /** The agent step(s) running now. */
  current: string[];
  durationMs: number | null;
  usage: Usage | null;
  unreported: number;
  quality: string | null;
  qualityOk: boolean;
  revisions: number;
  failedAgents: string[];
  sources: AgentSource[];
  error: string | null;
  responsePrivacy?: ResponsePrivacy;
}

const QUALITY: Record<AgentRunResult['quality']['status'], string> = {
  approved: 'Approved',
  rejected: 'Not approved: objections remain',
  unverified: 'Unverified: not reviewed',
};

const names = (ids: AgentId[]) => ids.map((a) => AGENT_NAMES[a] ?? a);
const count = (v: unknown): number => (typeof v === 'number' ? v : 0);

function step(node: ExecutionNode): RunStep {
  const router = node.id === 'agent_routing';
  return {
    nodeId: node.id,
    agentId: router ? 'router' : (node.agent_id as AgentId),
    name: router ? 'Query Router' : node.name,
    status: node.status,
    durationMs: node.duration_ms,
    usage: node.usage,
    unreported: count(node.output?.calls_without_usage),
    retries: Math.max(0, node.attempts - 1),
    error: node.error?.message ?? null,
  };
}

export function runRecord(s: ExecutionSnapshot): RunRecord {
  const result = s.status === 'completed' ? (s.result as unknown as AgentRunResult | null) : null;
  const routing = s.orchestration?.routing;
  return {
    status: s.status,
    category: routing?.task_category ? routing.task_category.replace(/_/g, ' ') : null,
    selected: names(s.orchestration?.selected_agents ?? []),
    usedFallbackRouting: routing?.source === 'fallback',
    steps: s.nodes.filter((n) => n.agent_id || n.id === 'agent_routing').map(step),
    current: s.nodes.filter((n) => n.status === 'running').map((n) => n.name),
    durationMs: s.completed_at ? s.duration_ms : null,
    usage: result?.usage ?? null,
    unreported: result?.calls_without_usage ?? 0,
    quality: result ? QUALITY[result.quality.status] : null,
    qualityOk: result?.quality.status === 'approved',
    revisions: result?.quality.revisions ?? 0,
    failedAgents: names(result?.failed_agents ?? []),
    sources: result?.sources ?? [],
    error: s.error?.message ?? null,
    responsePrivacy: result?.response_privacy,
  };
}

export function usageLine(usage: Usage | null | undefined): string {
  if (usage?.total_tokens == null) return 'Tokens unavailable';
  const part = (v: number | null) => (v == null ? 'unavailable' : String(v));
  return `In ${part(usage.input_tokens)} · Out ${part(usage.output_tokens)} · Total ${usage.total_tokens}`;
}

export function runHeadline(r: RunRecord): string {
  const done = r.steps.filter((s) => s.status === 'completed').length;
  if (r.status === 'completed') return `${r.selected.length} agents · ${r.failedAgents.length ? 'completed with failures' : 'completed'}`;
  if (r.status === 'failed') return 'Failed';
  if (r.status === 'cancelled') return 'Cancelled';
  if (!r.selected.length) return 'Understanding your request…';
  if (r.current.length) return `Running: ${r.current.join(' + ')} · ${done}/${r.steps.length}`;
  return `Starting agents · ${done}/${r.steps.length}`;
}

/** The request Chat sends: the latest question plus earlier turns, within the server's limits. */
export function chatHistory(messages: { role: 'user' | 'assistant'; content: string }[]) {
  const last = messages.map((m) => m.role).lastIndexOf('user');
  return {
    query: messages[last]?.content ?? '',
    history: messages.slice(0, Math.max(0, last)).slice(-30).map((m) => ({ role: m.role, content: m.content.slice(0, 8000) })),
  };
}
