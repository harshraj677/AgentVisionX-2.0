'use client';
import { Plus } from 'lucide-react';
import { createPortal } from 'react-dom';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';

import { ChatWorkflow, StepInspection } from '~/components/chat-workflow';
import { Reply } from '~/components/run';
import { ChatComposer } from '~/components/chat-composer';
import { HistoryPopover } from '~/components/history-popover';
import { useHeaderSlots } from '~/components/shell';
import { Button, ErrorNote } from '~/components/ui';
import { useChat } from '~/lib/chat';
import { useLiveExecution } from '~/lib/live';

export default function ChatPage() {
  const chat = useChat();
  const [activeId, setActiveId] = useState<string | null>(null);
  const [focusId, setFocusId] = useState<string | null>(null);
  const [selectedStep, setSelectedStep] = useState<string | null>(null);
  const slots = useHeaderSlots();
  const end = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const scrollTop = useRef(0);
  const composer = useRef<HTMLTextAreaElement>(null);
  const focusComposer = useRef(false);
  const conversation = chat.conversations.find((c) => c.id === activeId);
  const status = chat.statusOf(activeId);
  const sending = status?.state === 'sending';
  const lastWithRun = [...(conversation?.messages ?? [])].reverse().find((m) => m.executionId);
  // The workflow strip follows the newest execution of this conversation unless the user picked an older one.
  const awaitingStart = conversation?.messages.at(-1)?.role === 'user' && !conversation.messages.at(-1)!.executionId && !status?.executionId;
  const executionId = awaitingStart ? undefined : status?.executionId ?? (focusId && conversation?.messages.some((m) => m.executionId === focusId) ? focusId : lastWithRun?.executionId);
  const savedRun = conversation?.messages.find((m) => m.executionId === executionId && m.run)?.run;
  const live = useLiveExecution(executionId);
  const inspected = live.snapshot?.nodes.find((n) => n.id === selectedStep) ?? null;
  const inspecting = inspected !== null;
  const unanswered = conversation?.messages.at(-1)?.role === 'user' ? conversation.messages.at(-1) : undefined;

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' });
  }, [conversation?.messages.length, status?.state, status?.executionId]);

  // Chat and step inspection are separate views. The conversation is unmounted while inspecting, so its scroll position
  // is kept here and put back on return (the draft lives in state and survives too).
  useLayoutEffect(() => {
    if (!inspecting && scroller.current) scroller.current.scrollTop = scrollTop.current;
    if (!inspecting && focusComposer.current) {
      focusComposer.current = false;
      composer.current?.focus();
    }
  }, [inspecting]);
  const select = (id: string | null) => {
    if (id && scroller.current) scrollTop.current = scroller.current.scrollTop;
    setSelectedStep(id);
  };

  useEffect(() => {
    setFocusId(null);
    setSelectedStep(null);
  }, [activeId]);
  useEffect(() => setSelectedStep(null), [executionId]);


  const newConversation = (
    <Button variant="secondary" onClick={() => setActiveId(null)}>
      <Plus className="size-4" /> New conversation
    </Button>
  );
  const history = (
    <HistoryPopover
      conversations={chat.conversations}
      activeId={activeId}
      onOpen={setActiveId}
      onDelete={(c) => {
        if (window.confirm('Delete this conversation from this browser?')) {
          chat.remove(c.id);
          if (c.id === activeId) setActiveId(null);
        }
      }}
    />
  );

  return (
    <div className="-m-4 flex h-[calc(100%+2rem)] flex-col overflow-hidden bg-panel lg:-m-6 lg:h-[calc(100%+3rem)]">
      {slots.leading && slots.trailing ? (
        <>
          {createPortal(newConversation, slots.leading)}
          {createPortal(history, slots.trailing)}
        </>
      ) : (
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-line px-4 py-1.5 lg:px-8">
          {newConversation}
          {history}
        </div>
      )}

      {executionId ? <ChatWorkflow live={live} saved={savedRun} selected={selectedStep} onSelect={select} /> : null}

      {inspecting && live.snapshot ? (
        <StepInspection
          snapshot={live.snapshot}
          node={inspected}
          onBack={() => setSelectedStep(null)}
          onContinue={() => {
            focusComposer.current = true;
            setSelectedStep(null);
          }}
        />
      ) : (
        <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto" data-testid="conversation">
          <div className="space-y-5 px-6 py-4 lg:px-8">
            {!conversation ? (
              <div className="pt-10 text-center">
                <h2 className="text-lg font-semibold">What would you like to work on?</h2>
                <p className="mx-auto mt-1 max-w-md text-muted">
                  The server picks the agents for each question. Messages are checked for sensitive data first; a web search
                  query may be sent to Tavily and your text to Gemini.
                </p>
              </div>
            ) : null}
            {conversation?.messages.map((m, i, all) =>
              m.role === 'user' ? (
                <div key={m.id} className="flex justify-end">
                  <div className="max-w-[min(85%,110ch)]">
                    {m.documents?.length ? <p className="mb-1 text-right text-xs text-muted">{m.documents.map((d) => d.filename).join(', ')}</p> : null}
                    {m.agents?.length ? <p className="mb-1 text-right text-xs text-muted">{m.agents[0] === 'search' ? 'Web search' : 'Deep research'}</p> : null}
                    <p className="whitespace-pre-wrap break-words rounded-lg bg-accent-soft px-3.5 py-2">{m.content}</p>
                  </div>
                </div>
              ) : (
                <Reply
                  key={m.id}
                  message={m}
                  focused={m.executionId === executionId}
                  onShowWorkflow={setFocusId}
                  onRegenerate={i === all.length - 1 && !m.note && !sending && activeId ? () => chat.regenerate(activeId) : undefined}
                />
              ),
            )}
            {sending ? (
              <p role="status" className="text-muted">
                {status?.executionId ? 'Working… the workflow above shows progress.' : 'Sending…'}
              </p>
            ) : null}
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
      )}

      <ChatComposer
        activeId={activeId}
        setActiveId={setActiveId}
        executionId={executionId}
        visible={!inspecting}
        inputRef={composer}
        onSent={() => {
          setFocusId(null);
          setSelectedStep(null);
        }}
      />
    </div>
  );
}
