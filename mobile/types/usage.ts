// Mirrors backend/app/schemas/usage.py and AgentInfo in schemas/agents.py (checked by backend/tests/test_mobile_contract.py).
// A null token figure means no call reported it; it never means zero.

export interface TokenTotals {
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  model_calls: number;
  calls_without_usage: number;
}

export interface ExecutionCounts {
  total: number;
  completed: number;
  failed: number;
  cancelled: number;
}

export interface ModelUsage extends TokenTotals {
  provider: string;
  model: string;
}

export interface ProviderQuota {
  provider: string;
  available: boolean;
  message: string;
  unit: string | null;
  used: number | null;
  limit: number | null;
  remaining: number | null;
}

export interface UsageSummary {
  totals: TokenTotals;
  executions: ExecutionCounts;
  models: ModelUsage[];
  quota: ProviderQuota[];
  rate_limit_errors: number;
  persistence: 'sqlite' | 'memory';
  tracking_since: string | null;
}

export interface AgentUsage extends TokenTotals {
  agent_id: string;
  name: string;
  uses_model: boolean;
  runs: number;
  succeeded: number;
  failed: number;
  cancelled: number;
  average_duration_ms: number | null;
}

export interface AgentUsageList {
  agents: AgentUsage[];
}

export type UsageBucketSize = 'day' | 'week' | 'month';

export interface UsageBucket extends TokenTotals {
  start: string;
  executions: number;
  by_agent: Record<string, number>;
}

export interface UsageHistory {
  bucket: 'day' | 'week' | 'month';
  buckets: UsageBucket[];
}

export interface UsageExecution extends TokenTotals {
  execution_id: string;
  conversation_id: string | null;
  workflow: string;
  status: string;
  category: string | null;
  agents: string[];
  duration_ms: number | null;
  started_at: string;
}

export interface UsageExecutions {
  executions: UsageExecution[];
  conversation_totals: TokenTotals | null;
}

export interface AgentInfo {
  id: string;
  name: string;
  purpose: string;
  description: string;
  provider: string | null;
  models: string[];
  enabled: boolean;
  disabled_reason: string | null;
}

export interface AgentRegistryOut {
  agents: AgentInfo[];
}
