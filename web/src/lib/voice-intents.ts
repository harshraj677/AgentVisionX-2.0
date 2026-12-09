/** What a spoken (or typed) command asks for. Pure and deterministic: inspection commands are matched by rules and
 *  answered from real execution data; everything else is an ordinary question for the agents (the server's router
 *  decides which). Nothing here calls a model, and nothing is chosen at random. */
import type { AgentId } from '@/types/agents';

export type Reference = 'latest' | 'previous';

export type Intent =
  | { kind: 'stop_speaking' }
  | { kind: 'cancel' }
  | { kind: 'clear' }
  | { kind: 'evaluate'; ref: Reference }
  | { kind: 'summary_today' }
  | { kind: 'status'; ref: Reference }
  | { kind: 'steps'; ref: Reference }
  | { kind: 'slowest'; ref: Reference }
  | { kind: 'duration'; ref: Reference }
  | { kind: 'tokens'; ref: Reference }
  | { kind: 'sources'; ref: Reference }
  | { kind: 'quality'; ref: Reference }
  | { kind: 'errors'; ref: Reference }
  | { kind: 'result'; ref: Reference }
  | { kind: 'agent'; ref: Reference; agent: AgentId | null }
  | { kind: 'datasets' }
  | { kind: 'ask'; text: string };

const AGENT = /\b(search|research|analysis|writing|quality)\s+agent\b/;

export const normalise = (text: string) =>
  text
    .toLowerCase()
    .replace(/[’']/g, "'")
    .replace(/[^a-z0-9' ]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

export function interpret(raw: string): Intent {
  const t = normalise(raw);
  const ref: Reference = /\b(previous|prior|earlier|before that|one before)\b/.test(t) ? 'previous' : 'latest';

  if (/^(stop|quiet|be quiet|stop talking|stop speaking|shut up|silence)$/.test(t)) return { kind: 'stop_speaking' };
  if (/^(cancel|abort)( (that|it|this))?$/.test(t) || /\b(cancel|abort|stop)\b.*\b(execution|run|workflow|request|search)\b/.test(t)) return { kind: 'cancel' };
  if (/\b(clear|reset|erase)\b.*\b(conversation|chat|history)\b/.test(t)) return { kind: 'clear' };
  if (/\brun\b.*\bevaluations?\b/.test(t)) return { kind: 'datasets' };
  if (/\b(evaluate|assess|grade|score)\b/.test(t) && !/\b(evaluate|assess)\b.*\b(options|tradeoffs|frameworks?|vendors?)\b/.test(t)) return { kind: 'evaluate', ref };
  if (/\b(summari[sz]e|summary|overview|how many)\b.*\b(today'?s?|executions|runs)\b/.test(t) || /\btoday'?s? (executions|runs)\b/.test(t)) return { kind: 'summary_today' };
  if (/\bwhy\b.*\b(fail|failed|error|wrong)\b|\bwhat (went wrong|error)\b|\b(any )?errors?\b.*\b(execution|run|last|previous)\b/.test(t)) return { kind: 'errors', ref };
  if (/\bwhat('s| is) (happening|going on)( right)?( now)?$|\b(happening|going on) (with|in) (the|this|my) (execution|run|workflow)\b|\bcurrently running\b|\bwhich step is\b|\bcurrent step\b|\bexecution progress\b|\bhow far (along|is)\b/.test(t)) return { kind: 'status', ref };
  if (/\b(which|what)\b.*\b(agent|step)\b.*\b(took|longest|slowest|most time)\b|\bslowest (agent|step)\b/.test(t)) return { kind: 'slowest', ref };
  if (/\bexecution steps\b|\b(show|list|read)\b.*\bsteps\b|\bwhat steps\b|\bwhich agents\b.*\b(ran|run|executed|used)\b|\bagents (that )?(ran|executed)\b/.test(t)) return { kind: 'steps', ref };
  const agent = AGENT.exec(t)?.[1] as AgentId | undefined;
  if (agent && /\b(explain|what did|what does|show|output|result|how did|did the)\b/.test(t)) return { kind: 'agent', ref, agent };
  if (/\b(show|explain|what did)\b.*\b(agent)\b/.test(t) && !agent) return { kind: 'agent', ref, agent: null };
  if (/\bhow many tokens\b|\btoken (usage|count)\b|\btokens (were |was )?used\b|\btotal tokens\b/.test(t)) return { kind: 'tokens', ref };
  if (/\bwhat sources\b|\bwhich sources\b|\b(show|list) (the )?(sources|citations)\b|\bsources (were )?found\b/.test(t)) return { kind: 'sources', ref };
  if (/\bquality (check|review)\b.*\b(success|pass|approve|ok)\w*|\b(was|did)\b.*\bquality\b.*\b(success|pass|approve)\w*/.test(t)) return { kind: 'quality', ref };
  if (/\bhow long\b.*\b(take|took|did|was)\b|\bexecution (time|duration)\b|\btotal (time|duration)\b/.test(t)) return { kind: 'duration', ref };
  if (/\b(read|repeat|say|show)\b.*\b(final |last )?(result|answer|response)\b/.test(t)) return { kind: 'result', ref };
  return { kind: 'ask', text: raw.trim() };
}

/** Intents that need to know which execution is meant. */
export const needsExecution = (i: Intent): i is Extract<Intent, { ref: Reference }> => 'ref' in i;
