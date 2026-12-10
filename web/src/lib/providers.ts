/** AI provider management (backend/app/schemas/providers.py). API keys never reach the browser: the server only says
 *  whether each one is set. */
import { request } from './api';

export type ProviderName = 'gemini' | 'openai' | 'xai' | 'deepseek' | 'anthropic';

export interface AgentPolicy {
  enabled: boolean;
  primary_provider: ProviderName | null;
  primary_model: string | null;
  backup_provider: ProviderName | null;
  backup_model: string | null;
  timeout_seconds: number | null;
  max_retries: number | null;
  max_output_tokens: number | null;
}

export interface ProviderConfig {
  priority: ProviderName[];
  enabled: Partial<Record<ProviderName, boolean>>;
  models: Partial<Record<ProviderName, string>>;
  max_retries: number | null;
  agents: Record<string, AgentPolicy>;
}

export interface ProviderInfo {
  name: ProviderName;
  label: string;
  configured: boolean;
  enabled: boolean;
  key_variable: string;
  model: string | null;
  models: string[];
  role: 'primary' | 'backup' | 'none';
  available: boolean;
  unavailable_reason: string | null;
  verified_at: string | null;
  last_success_at: string | null;
  average_latency_ms: number | null;
  requests: number;
  failures: number;
  backup_calls: number;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  calls_without_usage: number;
  estimated_cost: number | null;
  calls_without_cost: number;
  recent_errors: { ts: string; model: string; code: string }[];
  recent_fallbacks: { ts: string; model: string; agent: string | null; reason: string }[];
}

export interface AgentSetting {
  agent_id: string;
  name: string;
  uses_model: boolean;
  can_disable: boolean;
  policy: AgentPolicy | null;
}

export interface ProvidersData {
  providers: ProviderInfo[];
  config: ProviderConfig;
  agents: AgentSetting[];
  priority: ProviderName[];
  can_edit: boolean;
  your_user_id: string | null;
  fallback_mode: string;
}

export interface ProviderTest {
  provider: ProviderName;
  model: string;
  ok: boolean;
  latency_ms: number | null;
  code: string | null;
  message: string;
}

export const providersApi = {
  list: () => request<ProvidersData>('/api/providers'),
  save: (config: ProviderConfig) => request<ProvidersData>('/api/providers/config', { method: 'PUT', body: JSON.stringify(config) }),
  test: (name: ProviderName) => request<ProviderTest>(`/api/providers/${encodeURIComponent(name)}/test`, { method: 'POST' }, true, 90_000),
};
