// Mirrors backend/app/schemas/execution.py (checked by backend/tests/test_mobile_contract.py).
import type { ChatResponse, Usage } from '@/types/chat';
import type { ResearchRequest, ResearchResponse } from '@/types/research';

export type WorkflowName = 'chat' | 'research';
export type ExecutionStatus = 'pending' | 'running' | 'completed' | 'failed';
export type NodeStatus = 'pending' | 'running' | 'completed' | 'failed' | 'skipped';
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
  type: 'input' | 'privacy' | 'routing' | 'retrieval' | 'generation' | 'validation';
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
  /** ChatResponse or ResearchResponse once completed. */
  result: Record<string, unknown> | null;
  logs: ExecutionLog[];
  unavailable_stages: UnavailableStage[];
  last_seq: number;
}

export type ExecutionEventType =
  | 'execution.started'
  | 'execution.completed'
  | 'execution.failed'
  | 'node.started'
  | 'node.completed'
  | 'node.failed'
  | 'node.skipped'
  | 'node.log';

/** One WebSocket event (not part of the OpenAPI schema; see backend/app/api/executions.py). */
export interface ExecutionEvent {
  event_id: string;
  seq: number;
  execution_id: string;
  event_type: ExecutionEventType;
  timestamp: string;
  node_id: string | null;
  status: string | null;
  data: {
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
  | { workflow: 'research'; research: ResearchRequest };

export type ExecutionResult = ChatResponse | ResearchResponse;
