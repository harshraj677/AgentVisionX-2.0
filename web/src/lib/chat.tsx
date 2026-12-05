'use client';
/** Conversations and sending. Every message goes to the same multi-agent workflow as the mobile app; the server picks
 *  the agents. History is kept in this browser per signed-in user. No token is ever stored here. */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { chatHistory, runRecord, type RunRecord } from '@/services/runRecord';
import type { AgentRunResult } from '@/types/agents';
import type { ExecutionSnapshot } from '@/types/execution';

import { api, ApiError } from './api';
import { hold } from './live';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  createdAt: number;
  executionId?: string;
  run?: RunRecord;
}

export interface Conversation {
  id: string;
  title: string;
  updatedAt: number;
  messages: ChatMessage[];
}

export interface SendStatus {
  state: 'sending' | 'error' | 'confirm';
  message?: string;
  executionId?: string;
}

interface ChatValue {
  conversations: Conversation[];
  statusOf: (id: string | null) => SendStatus | undefined;
  send: (id: string | null, text: string) => string;
  /** Re-sends the unanswered message; `acknowledged` confirms a privacy warning the user has just seen. */
  retry: (id: string, acknowledged?: boolean) => void;
  discard: (id: string) => void;
  remove: (id: string) => void;
}

const Ctx = createContext<ChatValue | null>(null);
const makeId = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
const MAX_CONVERSATIONS = 50;

export function ChatProvider({ userId, children }: { userId: string; children: ReactNode }) {
  const key = `agentvision.web.conversations.${userId}`;
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [statuses, setStatuses] = useState<Record<string, SendStatus | undefined>>({});
  const latest = useRef<Conversation[]>([]);

  const update = useCallback(
    (fn: (prev: Conversation[]) => Conversation[]) => {
      latest.current = fn(latest.current).slice(0, MAX_CONVERSATIONS);
      setConversations(latest.current);
      try {
        localStorage.setItem(key, JSON.stringify(latest.current));
      } catch {
        // Storage full or blocked: history just is not kept.
      }
    },
    [key],
  );

  useEffect(() => {
    try {
      const stored = JSON.parse(localStorage.getItem(key) ?? '[]');
      if (Array.isArray(stored)) {
        latest.current = stored;
        setConversations(stored);
      }
    } catch {
      // Unreadable history is ignored.
    }
  }, [key]);

  const setStatus = useCallback((id: string, status: SendStatus | undefined) => setStatuses((p) => ({ ...p, [id]: status })), []);
  const patch = useCallback(
    (id: string, fn: (c: Conversation) => Conversation) => update((all) => all.map((c) => (c.id === id ? fn(c) : c))),
    [update],
  );

  const fail = useCallback(
    (id: string, e: unknown, executionId?: string) => {
      const code = e instanceof ApiError ? e.code : '';
      const message = e instanceof Error ? e.message : 'Something went wrong.';
      setStatus(id, { state: code === 'privacy_confirmation_required' ? 'confirm' : 'error', message, executionId });
    },
    [setStatus],
  );

  /** Waits for an execution to finish and stores its reply. */
  const finish = useCallback(
    async (id: string, executionId: string, initial?: ExecutionSnapshot) => {
      setStatus(id, { state: 'sending', executionId });
      const handle = hold(executionId, initial);
      let final: ExecutionSnapshot;
      try {
        final = await handle.done;
      } finally {
        handle.release();
      }
      const result = final.result as unknown as AgentRunResult | null;
      if (final.status !== 'completed' || typeof result?.response !== 'string') {
        const e = final.error;
        throw new ApiError(
          final.status === 'cancelled' ? 'You cancelled this request.' : (e?.message ?? 'The request failed.'),
          e?.code ?? final.status,
          e?.status_code,
          undefined,
          e?.details,
        );
      }
      patch(id, (c) =>
        c.messages.at(-1)?.role !== 'user'
          ? c
          : {
              ...c,
              updatedAt: Date.now(),
              messages: [...c.messages, { id: makeId(), role: 'assistant', content: result.response, createdAt: Date.now(), executionId, run: runRecord(final) }],
            },
      );
      setStatus(id, undefined);
    },
    [patch, setStatus],
  );

  const run = useCallback(
    async (id: string, acknowledged: boolean) => {
      const conversation = latest.current.find((c) => c.id === id);
      const last = conversation?.messages.at(-1);
      if (!conversation || last?.role !== 'user') return;
      setStatus(id, { state: 'sending' });
      let executionId: string | undefined;
      try {
        const started = await api.startExecution({
          workflow: 'agents',
          // Not acknowledged up front: a privacy warning comes back for the user to read and confirm.
          agents: { ...chatHistory(conversation.messages), conversation_id: id, privacy_ack: acknowledged },
        });
        executionId = started.execution_id;
        patch(id, (c) => ({ ...c, messages: c.messages.map((m) => (m.id === last.id ? { ...m, executionId } : m)) }));
        await finish(id, executionId, started);
      } catch (e) {
        fail(id, e, executionId);
      }
    },
    [fail, finish, patch, setStatus],
  );

  const resumed = useRef(false);
  useEffect(() => {
    if (resumed.current || !conversations.length) return;
    resumed.current = true;
    for (const c of latest.current) {
      const last = c.messages.at(-1);
      if (last?.role === 'user' && last.executionId) finish(c.id, last.executionId).catch((e) => fail(c.id, e, last.executionId));
    }
  }, [conversations, fail, finish]);

  const send = useCallback(
    (id: string | null, text: string) => {
      resumed.current = true;
      const now = Date.now();
      const message: ChatMessage = { id: makeId(), role: 'user', content: text, createdAt: now };
      const target = id && latest.current.some((c) => c.id === id) ? id : makeId();
      if (target === id) {
        // An unanswered message is replaced, so a refused or failed one is not carried into the history.
        patch(target, (c) => ({
          ...c,
          updatedAt: now,
          messages: [...(c.messages.at(-1)?.role === 'user' ? c.messages.slice(0, -1) : c.messages), message],
        }));
      } else {
        const title = text.length > 48 ? `${text.slice(0, 48).trim()}…` : text;
        update((all) => [{ id: target, title, updatedAt: now, messages: [message] }, ...all]);
      }
      void run(target, false);
      return target;
    },
    [patch, run, update],
  );

  const value = useMemo<ChatValue>(
    () => ({
      conversations,
      statusOf: (id) => (id ? statuses[id] : undefined),
      send,
      retry: (id, acknowledged = false) => void run(id, acknowledged),
      discard: (id) => {
        patch(id, (c) => ({ ...c, messages: c.messages.at(-1)?.role === 'user' ? c.messages.slice(0, -1) : c.messages }));
        setStatus(id, undefined);
      },
      remove: (id) => update((all) => all.filter((c) => c.id !== id)),
    }),
    [conversations, statuses, send, run, patch, setStatus, update],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useChat(): ChatValue {
  const value = useContext(Ctx);
  if (!value) throw new Error('useChat must be used inside ChatProvider');
  return value;
}
