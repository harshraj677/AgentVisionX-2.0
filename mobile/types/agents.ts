// Multi-agent requests and results. AgentsRequest mirrors backend/app/schemas/agents.py; AgentRunResult is the
// `result` of a completed execution with workflow 'agents' (see backend/app/agents/orchestrator.py).
import type { PromptSource, ResponsePrivacy, RoutingPolicy, Usage } from '@/types/chat';
import type { DocumentReferences } from '@/types/documents';

export type AgentId = 'search' | 'research' | 'analysis' | 'writing' | 'quality';

export interface AgentsRequest {
  agents?: AgentId[] | null;
  origin?: 'playground' | null;
  prompt_version_id?: string | null;
  query: string;
  history?: { role: 'user' | 'assistant'; content: string }[];
  conversation_id?: string;
  privacy_ack: boolean;
  /** Uploaded documents the agents may read for this question. */
  document_ids?: string[];
  prompt_source?: PromptSource;
  routing_policy?: RoutingPolicy;
  model?: string;
  search_depth?: 'basic' | 'advanced';
  max_sources?: number;
  time_range?: 'day' | 'week' | 'month' | 'year';
}

export interface RoutingDecision {
  selected_agents: AgentId[];
  reasoning: string;
  task_category?: string;
  source: 'model' | 'fallback' | 'manual';
  fallback_reason: string | null;
}

export interface Orchestration {
  routing: RoutingDecision;
  selected_agents: AgentId[];
  max_concurrency: number;
  max_revisions: number;
  revisions: number;
}

export interface QualityReview {
  approved: boolean;
  addresses_request: boolean;
  unsupported_claims: string[];
  citation_issues: string[];
  missing_information: string[];
  corrections: string[];
  summary: string;
}

export interface AgentSource {
  id: number;
  title: string;
  url: string;
  domain: string;
  snippet: string | null;
  published_date: string | null;
  retrieved_at: string;
  flags: string[];
  cited?: boolean;
  /** Relevance as the search service reported it. */
  score?: number | null;
}

export interface AgentRunResult {
  response: string;
  selected_agents: AgentId[];
  routing: RoutingDecision;
  /** 'unverified' = no review exists for the returned draft. */
  quality: { status: 'approved' | 'rejected' | 'unverified'; approved: boolean; revisions: number; review: QualityReview | null };
  sources: AgentSource[];
  degraded: boolean;
  failed_agents: AgentId[];
  usage: Usage;
  calls_without_usage?: number;
  models: string[];
  response_privacy: ResponsePrivacy;
  document_references?: DocumentReferences | null;
  /** Present only when a backup model wrote part of the answer. */
  model_fallbacks?: ModelFallback[];
}

export interface ModelFallback {
  agent: string | null;
  provider: string;
  model: string;
  reason: string | null;
}
