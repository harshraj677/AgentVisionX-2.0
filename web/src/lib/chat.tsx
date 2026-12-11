'use client';
/** Conversations and sending. Every message goes to the same multi-agent workflow as the mobile app; the server picks
 *  the agents. History is kept in this browser per signed-in user. No token is ever stored here. */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { chatHistory, runRecord, type RunRecord } from '@/services/runRecord';
import type { AgentId, AgentRunResult, ModelFallback } from '@/types/agents';
import type { DocumentReference } from '@/types/documents';
import type { ExecutionSnapshot } from '@/types/execution';

import { api, ApiError } from './api';
import { scopeHeaders } from './documents';
import { hold } from './live';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  createdAt: number;
  executionId?: string;
  run?: RunRecord;
  /** A message the app wrote locally (an answer about an execution, from a voice command). Not sent to the agents as context. */
  note?: boolean;
  /** Tool chosen for this question: the agents to run instead of letting the router decide. */
  agents?: AgentId[];
  /** Documents the agents may read for this question. They carry over to follow-ups until detached. */
  documents?: { id: string; filename: string }[];
  /** Passages a document answer was built from. */
  passages?: DocumentReference[];
  evidence?: string;
  /** True when only part of the documents was read. */
  partial?: boolean;
  /** Present when a backup model wrote part of this reply. */
  fallbacks?: ModelFallback[];
}

export interface SendOptions {
  agents?: AgentId[];
  documents?: { id: string; filename: string }[];
}

export interface Conversation {
  id: string;
  title: string;
  updatedAt: number;
  messages: ChatMessage[];
}

export interface SendStatus {
  /** 'redact': the server refused the message until the flagged text is removed. */
  state: 'sending' | 'error' | 'confirm' | 'redact';
  message?: string;
  /** The redacted text, once the user asked for it. Nothing is sent until they choose to. */
  preview?: string;
  executionId?: string;
}

interface ChatValue {
  conversations: Conversation[];
  statusOf: (id: string | null) => SendStatus | undefined;
  send: (id: string | null, text: string, options?: SendOptions) => string;
  /** Adds a locally written question and answer (voice inspection commands) to a conversation. Starts one if `id` is null. */
  note: (id: string | null, question: string, answer: string) => string;
  /** Re-sends the unanswered message; `acknowledged` confirms a privacy warning the user has just seen. */
  retry: (id: string, acknowledged?: boolean) => void;
  discard: (id: string) => void;
  /** Asks the server to redact the unanswered message and shows the result. */
  redact: (id: string) => void;
  /** Replaces the unanswered message with the redacted text and sends that. */
  sendRedacted: (id: string) => void;
  /** Drops the last reply and asks the same question again (a new execution). */
  regenerate: (id: string) => void;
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
      const state = code === 'privacy_confirmation_required' ? 'confirm'
        : code === 'privacy_redaction_required' || code === 'privacy_blocked' ? 'redact' : 'error';
      setStatus(id, { state, message, executionId });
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
              messages: [
                ...c.messages,
                {
                  id: makeId(),
                  role: 'assistant',
                  content: result.response,
                  createdAt: Date.now(),
                  executionId,
                  run: runRecord(final),
                  ...(result.document_references
                    ? { passages: result.document_references.passages, evidence: result.document_references.evidence_status, partial: !result.document_references.complete }
                    : {}),
                  ...(result.model_fallbacks?.length ? { fallbacks: result.model_fallbacks } : {}),
                },
              ],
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
        const documentIds = last.documents?.map((d) => d.id) ?? [];
        const started = await api.startExecution(
          {
            workflow: 'agents',
            // Not acknowledged up front: a privacy warning comes back for the user to read and confirm.
            agents: {
              ...chatHistory(conversation.messages.filter((m) => !m.note)),
              conversation_id: id,
              privacy_ack: acknowledged,
              ...(last.agents?.length ? { agents: last.agents } : {}),
              ...(documentIds.length ? { document_ids: documentIds } : {}),
            },
          },
          documentIds.length ? await scopeHeaders() : undefined,
        );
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
    (id: string | null, text: string, options: SendOptions = {}) => {
      resumed.current = true;
      const now = Date.now();
      const message: ChatMessage = { id: makeId(), role: 'user', content: text, createdAt: now, ...(options.agents ? { agents: options.agents } : {}), ...(options.documents?.length ? { documents: options.documents } : {}) };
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

  const redact = useCallback(
    async (id: string) => {
      const last = latest.current.find((c) => c.id === id)?.messages.at(-1);
      if (last?.role !== 'user') return;
      try {
        const out = await api.redact(last.content);
        setStatus(id, out.scan.can_proceed && out.redacted_text !== last.content
          ? { state: 'redact', message: 'Check the redacted message before sending it.', preview: out.redacted_text }
          : { state: 'error', message: 'This message could not be redacted automatically. Write it again without the sensitive part.' });
      } catch (e) {
        setStatus(id, { state: 'redact', message: e instanceof Error ? e.message : 'The message could not be redacted.' });
      }
    },
    [setStatus],
  );

  const sendRedacted = useCallback(
    (id: string) => {
      const preview = statuses[id]?.preview;
      if (!preview) return;
      patch(id, (c) => ({
        ...c,
        // The title was cut from the first message, so it can hold the same sensitive text.
        title: c.messages.length === 1 ? (preview.length > 48 ? `${preview.slice(0, 48).trim()}…` : preview) : c.title,
        messages: c.messages.map((m, i) => (i === c.messages.length - 1 ? { ...m, content: preview, executionId: undefined } : m)),
      }));
      void run(id, false);
    },
    [patch, run, statuses],
  );

  const note = useCallback(
    (id: string | null, question: string, answer: string) => {
      const now = Date.now();
      const asked: ChatMessage = { id: makeId(), role: 'user', content: question, createdAt: now, note: true };
      const answered: ChatMessage = { id: makeId(), role: 'assistant', content: answer, createdAt: now + 1, note: true };
      const target = id && latest.current.some((c) => c.id === id) ? id : makeId();
      if (target === id) patch(target, (c) => ({ ...c, updatedAt: now, messages: [...c.messages, asked, answered] }));
      else update((all) => [{ id: target, title: question.length > 48 ? `${question.slice(0, 48).trim()}…` : question, updatedAt: now, messages: [asked, answered] }, ...all]);
      return target;
    },
    [patch, update],
  );

  const value = useMemo<ChatValue>(
    () => ({
      note,
      conversations,
      statusOf: (id) => (id ? statuses[id] : undefined),
      send,
      retry: (id, acknowledged = false) => void run(id, acknowledged),
      regenerate: (id) => {
        const c = latest.current.find((x) => x.id === id);
        if (!c || c.messages.at(-1)?.role !== 'assistant' || c.messages.at(-1)?.note || c.messages.at(-2)?.role !== 'user') return;
        patch(id, (x) => ({ ...x, messages: x.messages.slice(0, -1) }));
        void run(id, false);
      },
      discard: (id) => {
        patch(id, (c) => ({ ...c, messages: c.messages.at(-1)?.role === 'user' ? c.messages.slice(0, -1) : c.messages }));
        setStatus(id, undefined);
      },
      redact: (id) => void redact(id),
      sendRedacted,
      remove: (id) => update((all) => all.filter((c) => c.id !== id)),
    }),
    [conversations, statuses, send, note, run, patch, setStatus, update, redact, sendRedacted],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useChat(): ChatValue {
  const value = useContext(Ctx);
  if (!value) throw new Error('useChat must be used inside ChatProvider');
  return value;
}
