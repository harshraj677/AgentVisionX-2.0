// Mirrors backend/app/schemas/execution.py (checked by backend/tests/test_mobile_contract.py).
import type { AgentId, AgentRunResult, AgentsRequest, Orchestration } from '@/types/agents';
import type { ChatResponse, Usage } from '@/types/chat';
import type { ResearchRequest, ResearchResponse } from '@/types/research';

export type WorkflowName = 'chat' | 'research' | 'agents';
export type ExecutionStatus = 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';
export type NodeStatus = 'pending' | 'queued' | 'running' | 'completed' | 'failed' | 'skipped' | 'cancelled';
export type EdgeStatus = 'pending' | 'active' | 'completed' | 'skipped';
export type LogLevel = 'INFO' | 'WARNING' | 'ERROR';

export interface ExecutionError {
  code: string;
  message: string;
  status_code: number;
  details?: unknown;
}

export interface ExecutionNode {
  id: string;
  execution_id: string;
  name: string;
  type: 'input' | 'privacy' | 'routing' | 'retrieval' | 'generation' | 'validation' | 'agent';
  description: string;
  status: NodeStatus;
  input: Record<string, unknown> | null;
  output: Record<string, unknown> | null;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  error: { code: string; message: string } | null;
  /** Provider-reported only. */
  usage: Usage | null;
  /** Set on agent nodes only. */
  agent_id: AgentId | null;
  depends_on: string[];
  attempts: number;
}

export interface ExecutionEdge {
  id: string;
  source: string;
  target: string;
  status: EdgeStatus;
}

export interface ExecutionLog {
  id: number;
  timestamp: string;
  execution_id: string;
  node_id: string | null;
  level: LogLevel;
  message: string;
  kind?: 'info' | 'step' | 'model' | 'tool' | 'success';
}

export interface UnavailableStage {
  name: string;
  reason: string;
}

export interface ExecutionSnapshot {
  execution_id: string;
  workflow: WorkflowName;
  /** Null until the server's input privacy gate approves the text. */
  query: string | null;
  status: ExecutionStatus;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  nodes: ExecutionNode[];
  edges: ExecutionEdge[];
  current_node_id: string | null;
  error: ExecutionError | null;
  usage: Usage | null;
  /** ChatResponse, ResearchResponse or AgentRunResult once completed. */
  result: Record<string, unknown> | null;
  logs: ExecutionLog[];
  unavailable_stages: UnavailableStage[];
  /** Multi-agent only. */
  orchestration: Orchestration | null;
  last_seq: number;
}

export type ExecutionEventType =
  | 'execution.started'
  | 'execution.completed'
  | 'execution.failed'
  | 'execution.cancelled'
  | 'node.started'
  | 'node.completed'
  | 'node.failed'
  | 'node.skipped'
  | 'node.cancelled'
  | 'node.log'
  | 'agent.queued'
  | 'agent.started'
  | 'agent.completed'
  | 'agent.failed'
  | 'agent.skipped'
  | 'agent.cancelled'
  | 'agent.retrying'
  | 'agent.log'
  | 'orchestration.plan_created'
  | 'orchestration.started'
  | 'orchestration.completed'
  | 'orchestration.failed'
  | 'orchestration.cancelled'
  | 'quality.review_started'
  | 'quality.review_completed';

/** One WebSocket event (not part of the OpenAPI schema; see backend/app/api/executions.py). */
export interface ExecutionEvent {
  event_id: string;
  seq: number;
  execution_id: string;
  event_type: ExecutionEventType;
  timestamp: string;
  node_id: string | null;
  agent_id: string | null;
  status: string | null;
  data: {
    nodes?: ExecutionNode[];
    edges?: ExecutionEdge[];
    orchestration?: Orchestration | null;
    node?: ExecutionNode;
    log?: ExecutionLog;
    execution?: Partial<ExecutionSnapshot>;
    current_node_id?: string | null;
    query?: string | null;
  };
}

export type StreamMessage =
  | { type: 'snapshot'; snapshot: ExecutionSnapshot }
  | { type: 'event'; event: ExecutionEvent }
  | { type: 'heartbeat' }
  | { type: 'pong' }
  | { type: 'error'; code: string; message: string };

/** One row of GET /api/executions (server history). */
export interface ExecutionSummary {
  execution_id: string;
  workflow: WorkflowName;
  query: string | null;
  status: ExecutionStatus;
  created_at: string;
  duration_ms: number | null;
  agents: string[];
  category: string | null;
  usage: Usage | null;
  error: { code: string; message: string } | null;
  source: string;
}

export interface ExecutionList {
  executions: ExecutionSummary[];
  ttl_seconds: number;
  total: number;
  persisted: boolean;
  retention_days: number | null;
}

export type ExecutionRequest =
  | {
      workflow: 'chat';
      chat: {
        messages: { role: 'user' | 'assistant'; content: string }[];
        privacy_ack: boolean;
        prompt_source?: string;
        routing_policy?: string;
        model?: string;
      };
    }
  | { workflow: 'research'; research: ResearchRequest }
  | { workflow: 'agents'; agents: AgentsRequest };

export type ExecutionResult = ChatResponse | ResearchResponse | AgentRunResult;
