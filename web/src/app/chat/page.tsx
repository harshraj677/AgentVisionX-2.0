'use client';
import { Plus, Send, Trash2 } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';

import { LiveRun, Reply } from '~/components/run';
import { Button, ErrorNote } from '~/components/ui';
import { useChat } from '~/lib/chat';

export default function ChatPage() {
  const chat = useChat();
  const [activeId, setActiveId] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const end = useRef<HTMLDivElement>(null);
  const conversation = chat.conversations.find((c) => c.id === activeId);
  const status = chat.statusOf(activeId);
  const sending = status?.state === 'sending';
  const unanswered = conversation?.messages.at(-1)?.role === 'user' ? conversation.messages.at(-1) : undefined;

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' });
  }, [conversation?.messages.length, status?.state, status?.executionId]);

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    const text = draft.trim();
    if (!text || sending) return;
    setDraft('');
    setActiveId(chat.send(activeId, text));
  };

  return (
    <div className="-m-4 flex h-[calc(100%+2rem)] lg:-m-6 lg:h-[calc(100%+3rem)]">
      <aside aria-label="Conversations" className="hidden w-60 shrink-0 flex-col border-r border-line md:flex">
        <div className="p-2">
          <Button className="w-full" onClick={() => setActiveId(null)}>
            <Plus className="size-4" /> New conversation
          </Button>
        </div>
        <ul className="flex-1 overflow-y-auto px-2 pb-2">
          {chat.conversations.map((c) => (
            <li key={c.id} className={`group flex items-center rounded-md ${c.id === activeId ? 'bg-subtle' : 'hover:bg-subtle'}`}>
              <button type="button" className="min-w-0 flex-1 truncate px-2 py-1.5 text-left" onClick={() => setActiveId(c.id)}>
                {c.title}
              </button>
              <button
                type="button"
                aria-label={`Delete conversation ${c.title}`}
                className="px-2 text-muted opacity-0 group-hover:opacity-100 focus:opacity-100"
                onClick={() => {
                  if (window.confirm('Delete this conversation from this browser?')) {
                    chat.remove(c.id);
                    if (c.id === activeId) setActiveId(null);
                  }
                }}>
                <Trash2 className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
        <p className="border-t border-line p-2 text-xs text-muted">History is kept in this browser only.</p>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col bg-panel">
        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-3xl space-y-5 px-4 py-6">
            <Button className="md:hidden" onClick={() => setActiveId(null)}>
              <Plus className="size-4" /> New conversation
            </Button>
            {!conversation ? (
              <div className="pt-16 text-center">
                <h2 className="text-lg font-semibold">What would you like to work on?</h2>
                <p className="mx-auto mt-1 max-w-md text-muted">
                  The server picks the agents for each question. Messages are checked for sensitive data first; a web search
                  query may be sent to Tavily and your text to Gemini.
                </p>
              </div>
            ) : null}
            {conversation?.messages.map((m) =>
              m.role === 'user' ? (
                <div key={m.id} className="flex justify-end">
                  <p className="max-w-[85%] whitespace-pre-wrap break-words rounded-lg bg-subtle px-3.5 py-2">{m.content}</p>
                </div>
              ) : (
                <Reply key={m.id} message={m} />
              ),
            )}
            {unanswered && (status?.executionId ?? unanswered.executionId) && status?.state !== 'confirm' ? (
              <LiveRun key={status?.executionId ?? unanswered.executionId} executionId={(status?.executionId ?? unanswered.executionId)!} />
            ) : null}
            {sending && !status?.executionId ? <p role="status" className="text-muted">Sending…</p> : null}
            {activeId && status?.state === 'confirm' ? (
              <div role="alertdialog" aria-label="Privacy confirmation" className="rounded-md border border-warn/60 p-3">
                <p className="mb-2">{status.message}</p>
                <div className="flex gap-2">
                  <Button variant="primary" onClick={() => chat.retry(activeId, true)}>
                    Send anyway
                  </Button>
                  <Button onClick={() => chat.discard(activeId)}>Do not send</Button>
                </div>
              </div>
            ) : null}
            {activeId && status?.state === 'error' ? <ErrorNote error={status.message} onRetry={() => chat.retry(activeId)} /> : null}
            {activeId && unanswered && !status ? <ErrorNote error="No reply was received for this message." onRetry={() => chat.retry(activeId)} /> : null}
            <div ref={end} />
          </div>
        </div>
        <form onSubmit={submit} className="border-t border-line p-3">
          <div className="mx-auto flex max-w-3xl items-end gap-2">
            <textarea
              aria-label="Message"
              rows={2}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  submit();
                }
              }}
              placeholder="Ask a question. Enter to send, Shift+Enter for a new line."
              className="max-h-40 min-h-11 flex-1 resize-y rounded-md border border-line bg-bg px-3 py-2"
            />
            <Button type="submit" variant="primary" disabled={!draft.trim() || sending}>
              <Send className="size-4" /> Send
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
