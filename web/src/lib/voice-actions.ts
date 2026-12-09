/** Carries out a spoken command that is about an execution rather than a new question. Every answer is built from what the
 *  backend returns (execution snapshot, execution list, evaluation result); nothing is claimed unless the call succeeded. */
import type { ExecutionSnapshot } from '@/types/execution';

import { api } from './api';
import { lab } from './lab';
import type { Intent, Reference } from './voice-intents';
import { needsExecution } from './voice-intents';
import {
  describeAgent,
  describeDuration,
  describeErrors,
  describeEvaluation,
  describeQuality,
  describeResult,
  describeSlowest,
  describeSources,
  describeStatus,
  describeSteps,
  describeTokens,
  summarizeToday,
} from './voice-answers';

export interface ActionContext {
  /** The execution the Chat workflow strip shows: "that result" means this one. */
  executionId: string | undefined;
  /** Executions of the active conversation, oldest first. */
  executionIds: string[];
  /** The execution being waited for right now, if any. */
  runningId: string | undefined;
}

async function resolve(ref: Reference, ctx: ActionContext): Promise<string | undefined> {
  if (ref === 'latest' && (ctx.executionId ?? ctx.executionIds.at(-1))) return ctx.executionId ?? ctx.executionIds.at(-1);
  if (ref === 'previous' && ctx.executionIds.length > 1) return ctx.executionIds.at(-2);
  const rows = [...(await api.executions({ limit: 10 })).executions].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
  return rows[ref === 'previous' ? 1 : 0]?.execution_id;
}

async function inspect(intent: Extract<Intent, { ref: Reference }>, ctx: ActionContext): Promise<string> {
  if (intent.kind === 'agent' && !intent.agent) return 'Which agent do you mean: Search, Research, Analysis, Writing or Quality?';
  const id = await resolve(intent.ref, ctx);
  if (!id) return 'There is no execution to look at yet. Ask a question first.';
  const s: ExecutionSnapshot = await api.execution(id);
  const finished = s.status === 'completed' || s.status === 'failed' || s.status === 'cancelled';
  switch (intent.kind) {
    case 'status':
      return describeStatus(s);
    case 'steps':
      return describeSteps(s);
    case 'slowest':
      return describeSlowest(s);
    case 'duration':
      return describeDuration(s);
    case 'tokens':
      return describeTokens(s);
    case 'sources':
      return describeSources(s);
    case 'quality':
      return describeQuality(s);
    case 'errors':
      return describeErrors(s);
    case 'result':
      return describeResult(s) ?? 'This execution has no final answer.';
    case 'agent':
      return describeAgent(s, intent.agent!);
    case 'evaluate':
      return finished ? describeEvaluation(await lab.evaluateExecution(id, true)) : 'That execution is still running. Ask me to evaluate it once it has finished.';
  }
}

/** The answer text, or null when the command only has an effect (stop talking, clear). */
export async function runIntent(intent: Intent, ctx: ActionContext): Promise<string | null> {
  if (intent.kind === 'datasets') {
    return 'I evaluate executions that already ran: say "evaluate the last execution". Evaluation datasets run every case through the agents and spend model calls, so start those from the Evaluations page.';
  }
  if (intent.kind === 'summary_today') return summarizeToday((await api.executions({ limit: 200 })).executions);
  if (intent.kind === 'cancel') {
    const target = ctx.runningId ?? ctx.executionId;
    if (!target) return 'There is nothing running to cancel.';
    const s = await api.execution(target);
    if (s.status !== 'running' && s.status !== 'pending') return 'Nothing is running right now.';
    const after = await api.cancel(target);
    return after.status === 'cancelled' ? 'I cancelled the running execution.' : `I asked the server to cancel it; its status is now ${after.status}.`;
  }
  return needsExecution(intent) ? inspect(intent, ctx) : null;
}
