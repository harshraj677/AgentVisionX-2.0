/** Types and calls for the Playground, Agent Performance, Evaluations and Cost screens (web only), plus the small pure
 *  helpers they share. */
import type { Usage } from '@/types/chat';
import type { ExecutionStatus } from '@/types/execution';

import { request } from './api';
import { ApiError } from './api-error';

export type AgentName = 'search' | 'research' | 'analysis' | 'writing' | 'quality';

export interface RunOptions {
  agents?: AgentName[] | null;
  model?: string | null;
  search_depth?: 'basic' | 'advanced' | null;
  max_sources?: number | null;
  time_range?: 'day' | 'week' | 'month' | 'year' | null;
}

/** "Task type" decides which agents run. Writing and quality always do. */
export const TASK_TYPES: { key: string; label: string; agents: AgentName[] | null }[] = [
  { key: 'auto', label: 'Automatic (the router decides)', agents: null },
  { key: 'writing', label: 'Writing', agents: ['writing', 'quality'] },
  { key: 'analysis', label: 'Analysis or explanation', agents: ['analysis', 'writing', 'quality'] },
  { key: 'research', label: 'Web research', agents: ['search', 'research', 'writing', 'quality'] },
  { key: 'comparison', label: 'Researched comparison', agents: ['search', 'research', 'analysis', 'writing', 'quality'] },
];

export interface PromptVersion {
  id: string;
  version: number;
  text: string;
  config: RunOptions;
  created_at: string;
}
export interface Prompt {
  id: string;
  name: string;
  created_at: string;
  versions: PromptVersion[];
}
export interface PromptRun {
  execution_id: string;
  version_id: string;
  version: number;
  status: ExecutionStatus;
  created_at: string;
  duration_ms: number | null;
  usage: Usage | null;
  models: string[];
  agents: string[];
  quality_status: string | null;
  revisions: number | null;
  source_count: number;
  response: string | null;
  error: string | null;
}

export interface AgentPerformance {
  agent_id: AgentName;
  name: string;
  runs: number;
  completed: number;
  failed: number;
  cancelled: number;
  success_rate: number | null;
  average_duration_ms: number | null;
  average_tokens: number | null;
  runs_with_tokens: number;
  total_tokens: number | null;
  retries: number;
  timeouts: number;
  quality_revisions: number | null;
  failure_reasons: Record<string, number>;
}
export interface Performance {
  agents: AgentPerformance[];
  trend: { day: string; agent_id: AgentName; runs: number; failed: number; average_duration_ms: number | null; average_tokens: number | null }[];
  executions: number;
  truncated: boolean;
  categories: string[];
  history_since: string | null;
  retention_days: number;
}

export interface CostFigures {
  model_calls: number;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  estimated_cost: number | null;
  priced_calls: number;
  calls_without_usage: number;
  calls_without_price: number;
}
export type CostGroup = CostFigures & { key: string };
export interface Price {
  id: string | null;
  provider: string;
  model: string;
  input_per_mtok: number;
  output_per_mtok: number;
  note: string;
  effective_from: string | null;
  created_at: string | null;
  origin: 'entered' | 'server_config';
}
export interface BudgetStatus {
  period: 'day' | 'week' | 'month';
  amount: number;
  warn_percent: number;
  spent: number | null;
  unpriced_calls: number;
  percent: number | null;
  state: 'ok' | 'warning' | 'exceeded' | 'unknown';
}
export interface CostReport {
  currency: string;
  totals: CostFigures;
  by_model: CostGroup[];
  by_provider: CostGroup[];
  by_agent: CostGroup[];
  by_workflow: CostGroup[];
  by_execution: CostGroup[];
  trend: CostGroup[];
  prices: Price[];
  unpriced_models: string[];
  budgets: BudgetStatus[];
  tracking_since: string | null;
}

export interface EvalCase {
  question: string;
  expected: string;
  must_include: string[];
}
export interface Dataset {
  id: string;
  name: string;
  created_at: string;
  cases: EvalCase[];
}
export interface Judgement {
  relevance: number | null;
  factual_consistency: number | null;
  completeness: number | null;
  citation_quality: number | null;
  rationale: string;
}
export interface EvalResult {
  position: number;
  question: string;
  expected: string;
  execution_id: string | null;
  status: 'completed' | 'failed' | 'cancelled';
  response: string | null;
  error: string | null;
  duration_ms: number | null;
  total_tokens: number | null;
  agents: string[];
  must_include_total: number;
  must_include_found: number | null;
  missing_phrases: string[];
  reference_term_overlap: number | null;
  source_count: number;
  cited_source_count: number | null;
  invalid_citations: number | null;
  quality_agent_status: string | null;
  judgement: Judgement | null;
  judgement_error: string | null;
}
export interface EvalSummary {
  total: number;
  done: number;
  completed: number;
  failed: number;
  cases_with_required_phrases: number;
  cases_passing_required_phrases: number;
  average_reference_term_overlap: number | null;
  average_duration_ms: number | null;
  total_tokens: number | null;
  cases_with_tokens: number;
  judged: number;
  average_judgement: Record<string, number | null>;
  agents: Record<string, { name: string; runs: number; failed: number; average_duration_ms: number | null }>;
}
export interface EvalRun {
  id: string;
  dataset_id: string;
  label: string;
  status: 'running' | 'completed' | 'cancelled' | 'interrupted';
  model_assisted: boolean;
  config: RunOptions;
  created_at: string;
  completed_at: string | null;
  summary: EvalSummary;
  results: EvalResult[];
}

const post = (body?: unknown): RequestInit => ({ method: 'POST', ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
const enc = encodeURIComponent;
const query = (values: Record<string, string | number | undefined>) => {
  const params = new URLSearchParams(Object.entries(values).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]));
  return params.size ? `?${params}` : '';
};
const offset = () => -new Date().getTimezoneOffset();

export const lab = {
  /** Scores an execution that already ran. The deterministic checks always run; the judgement is one extra model call. */
  evaluateExecution: (id: string, modelAssisted: boolean) => request<EvalResult>(`/api/evaluations/executions/${enc(id)}`, post({ model_assisted: modelAssisted })),
  prompts: () => request<{ prompts: Prompt[] }>('/api/prompts'),
  createPrompt: (body: { name: string; text: string; config: RunOptions; privacy_ack: boolean }) => request<Prompt>('/api/prompts', post(body)),
  addVersion: (id: string, body: { text: string; config: RunOptions; privacy_ack: boolean }) => request<Prompt>(`/api/prompts/${enc(id)}/versions`, post(body)),
  promptRuns: (id: string) => request<{ runs: PromptRun[] }>(`/api/prompts/${enc(id)}/runs`),
  performance: (values: { since?: string; until?: string; source?: string; category?: string }) =>
    request<Performance>(`/api/performance/agents${query({ ...values, tz_offset_minutes: offset() })}`),
  cost: (bucket: string) => request<CostReport>(`/api/cost${query({ bucket, tz_offset_minutes: offset() })}`),
  addPrice: (body: Omit<Price, 'id' | 'created_at' | 'origin' | 'effective_from'> & { effective_from: string }) => request<CostReport>('/api/cost/prices', post(body)),
  setBudget: (body: { period: string; amount: number; warn_percent: number }) => request<CostReport>('/api/cost/budgets', post(body)),
  datasets: () => request<{ datasets: Dataset[] }>('/api/evaluations/datasets'),
  createDataset: (body: { name: string; cases: EvalCase[]; privacy_ack: boolean }) => request<Dataset>('/api/evaluations/datasets', post(body)),
  runs: (datasetId: string) => request<{ runs: EvalRun[] }>(`/api/evaluations/datasets/${enc(datasetId)}/runs`),
  startRun: (datasetId: string, body: { label: string; model_assisted: boolean; agents?: AgentName[] | null; privacy_ack?: boolean }) =>
    request<EvalRun>(`/api/evaluations/datasets/${enc(datasetId)}/runs`, post(body)),
  run: (id: string) => request<EvalRun>(`/api/evaluations/runs/${enc(id)}`),
  cancelRun: (id: string) => request<EvalRun>(`/api/evaluations/runs/${enc(id)}/cancel`, post()),
};

export const needsConfirmation = (e: unknown) => e instanceof ApiError && e.code === 'privacy_confirmation_required';

export const money = (value: number | null | undefined, currency = 'USD') =>
  value == null
    ? 'Unavailable'
    : new Intl.NumberFormat(undefined, { style: 'currency', currency, maximumFractionDigits: value !== 0 && Math.abs(value) < 1 ? 6 : 2 }).format(value);

export const percent = (share: number | null | undefined) => (share == null ? 'Unavailable' : `${Math.round(share * 100)}%`);

export type DiffLine = { kind: 'same' | 'removed' | 'added'; text: string };

/** Line differences between two texts (longest common subsequence). */
export function diffLines(before: string, after: string): DiffLine[] {
  const a = before.split('\n').slice(0, 1000);
  const b = after.split('\n').slice(0, 1000);
  const table = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) table[i][j] = a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
  }
  const out: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      out.push({ kind: 'same', text: a[i] });
      i++;
      j++;
    } else if (i < a.length && (j >= b.length || table[i + 1][j] >= table[i][j + 1])) out.push({ kind: 'removed', text: a[i++] });
    else out.push({ kind: 'added', text: b[j++] });
  }
  return out;
}
