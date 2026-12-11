/** Typed calls to the existing FastAPI backend. Response types are the mobile app's, which backend tests check
 *  against the server's schema. */
import type { HealthResponse, PrivacyRedactResult } from '@/types/chat';
import type { ExecutionEvent, ExecutionList, ExecutionLog, ExecutionRequest, ExecutionSnapshot, ExecutionSummary } from '@/types/execution';
import type { AgentRegistryOut, AgentUsageList, UsageBucketSize, UsageExecutions, UsageHistory, UsageSummary } from '@/types/usage';
import { validateExecution } from '@/services/executionState';

import { ApiError } from './api-error';
import { API_URL } from './config';

export { ApiError };

export type { ExecutionList, ExecutionSummary };

type TokenGetter = () => Promise<string>;
let getToken: TokenGetter | null = null;
export const setTokenGetter = (next: TokenGetter | null) => {
  getToken = next;
};

export async function accessToken(): Promise<string | null> {
  if (!getToken) return null;
  try {
    return await getToken();
  } catch {
    throw new ApiError('Your sign-in session has expired. Sign in again.', 'auth_expired', 401);
  }
}

export async function request<T>(path: string, init: RequestInit = {}, authed = true, timeoutMs = 20_000): Promise<T> {
  const token = authed ? await accessToken() : null;
  const headers: Record<string, string> = { ...(init.headers as Record<string, string> | undefined) };
  if (init.body) headers['Content-Type'] = 'application/json';
  if (token) headers.Authorization = `Bearer ${token}`;
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, { ...init, headers, signal: AbortSignal.timeout(timeoutMs) });
  } catch {
    throw new ApiError(`Cannot reach the backend at ${API_URL}. Check that it is running and allows this web address.`, 'network_error');
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const e = body?.error;
    throw new ApiError(e?.message ?? `The server returned HTTP ${response.status}.`, e?.code ?? 'http_error', response.status, e?.request_id, e?.details);
  }
  if (!body || typeof body !== 'object') throw new ApiError('The server sent an unexpected reply.', 'invalid_response');
  return body as T;
}

const id = encodeURIComponent;
const snapshot = async (path: string, init?: RequestInit): Promise<ExecutionSnapshot> => {
  const body = await request<unknown>(path, init);
  validateExecution(body);
  return body;
};

export const api = {
  /** The server's redaction of a prompt, so the user can read it before sending. */
  redact: (text: string) => request<PrivacyRedactResult>('/api/privacy/redact', { method: 'POST', body: JSON.stringify({ text }) }),
  health: () => request<HealthResponse>('/health', {}, false),
  ready: () => request<{ status: 'ok' | 'degraded'; database?: 'not_configured' | 'ok' | 'not_migrated' | 'unavailable' }>('/api/ready', {}, false),
  startExecution: (body: ExecutionRequest, headers?: Record<string, string>) => snapshot('/api/executions', { method: 'POST', body: JSON.stringify(body), headers }),
  execution: (executionId: string) => snapshot(`/api/executions/${id(executionId)}`),
  cancel: (executionId: string) => snapshot(`/api/executions/${id(executionId)}/cancel`, { method: 'POST' }),
  events: (executionId: string) => request<{ events: ExecutionEvent[]; last_seq: number }>(`/api/executions/${id(executionId)}/events`),
  logs: (executionId: string) => request<{ logs: ExecutionLog[] }>(`/api/executions/${id(executionId)}/logs`),
  executions: (query: { limit?: number; offset?: number; workflow?: string; status?: string; since?: string } = {}) => {
    const params = new URLSearchParams(Object.entries(query).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]));
    return request<ExecutionList>(`/api/executions${params.size ? `?${params}` : ''}`);
  },
  agents: () => request<AgentRegistryOut>('/api/agents'),
  usageSummary: () => request<UsageSummary>('/api/usage/summary'),
  usageAgents: () => request<AgentUsageList>('/api/usage/agents'),
  usageHistory: (bucket: UsageBucketSize, limit = 14) =>
    request<UsageHistory>(`/api/usage/history?bucket=${bucket}&limit=${limit}&tz_offset_minutes=${-new Date().getTimezoneOffset()}`),
  usageExecutions: (limit = 100, offset = 0) => request<UsageExecutions>(`/api/usage/executions?limit=${limit}&offset=${offset}`),
};
