'use client';
import { Plus } from 'lucide-react';
import { createPortal } from 'react-dom';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';

import { ChatWorkflow } from '~/components/chat-workflow';
import { IntelligencePanel, type PanelMode, type PanelTab } from '~/components/intelligence-panel';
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
  const [panelMode, setPanelMode] = useState<PanelMode>('normal');
  const [panelTab, setPanelTab] = useState<PanelTab>('logs');
  const step = live.snapshot?.nodes.some((n) => n.id === selectedStep) ? selectedStep : null;
  const maximized = panelMode === 'max' && !!live.snapshot;
  const unanswered = conversation?.messages.at(-1)?.role === 'user' ? conversation.messages.at(-1) : undefined;

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' });
  }, [conversation?.messages.length, status?.state, status?.executionId]);

  // A short window starts with the panel collapsed, so the reply keeps the room.
  useEffect(() => {
    if (window.innerHeight < 640) setPanelMode('min');
  }, []);

  // The conversation is hidden while the panel is maximized; its scroll position is put back afterwards.
  useLayoutEffect(() => {
    if (!maximized && scroller.current) scroller.current.scrollTop = scrollTop.current;
  }, [maximized]);
  const mode = (next: PanelMode) => {
    if (next === 'max' && !maximized && scroller.current) scrollTop.current = scroller.current.scrollTop;
    setPanelMode(next);
  };
  /** A step selects its details and its log lines: the logs stay open if they are showing, otherwise its details open. */
  const select = (id: string | null) => {
    setSelectedStep(id);
    if (!id) return;
    if (panelMode === 'min') setPanelMode('normal');
    if (panelTab !== 'logs') setPanelTab('details');
  };

  useEffect(() => {
    setFocusId(null);
    setSelectedStep(null);
  }, [activeId]);
  useEffect(() => setSelectedStep(null), [executionId]);


  const newConversation = (
    <Button variant="secondary" onClick={() => setActiveId(null)}>
      <Plus className="size-4" /> <span className="sr-only whitespace-nowrap sm:not-sr-only">New conversation</span>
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

      {executionId ? <ChatWorkflow live={live} saved={savedRun} selected={step} onSelect={select} /> : null}

      <div className="flex min-h-0 flex-1 flex-col">
        <div ref={scroller} hidden={maximized} className="min-h-0 flex-1 overflow-y-auto" data-testid="conversation">
          <div className="space-y-4 px-4 py-3 lg:px-6">
            {!conversation ? (
              <div className="pt-10 text-center">
                <h2 className="text-lg font-semibold">What would you like to work on?</h2>
                <p className="mx-auto mt-1 max-w-md text-muted">
                  The server picks the agents for each question. Messages are checked for sensitive data first; a web search
                  query may be sent to Tavily, and your text and attached document passages to the AI provider chosen in Settings.
                </p>
              </div>
            ) : null}
            {conversation?.messages.map((m, i, all) =>
              m.role === 'user' ? (
                <div key={m.id} className="flex justify-end">
                  <div className="max-w-[min(85%,90ch)]">
                    {m.documents?.length ? <p className="mb-1 text-right text-xs text-muted">{m.documents.map((d) => d.filename).join(', ')}</p> : null}
                    {m.agents?.length ? <p className="mb-1 text-right text-xs text-muted">{m.agents[0] === 'search' ? 'Web search' : 'Deep research'}</p> : null}
                    <p className="whitespace-pre-wrap break-words rounded-lg border border-accent/10 bg-accent-soft px-3.5 py-2 font-medium">{m.content}</p>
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
            {activeId && status?.state === 'redact' ? (
              <div role="alertdialog" aria-label="Redaction required" className="rounded-md border border-warn/60 p-3">
                <p className="mb-2">{status.message}</p>
                {status.preview ? <p className="mb-2 whitespace-pre-wrap break-words rounded-md bg-subtle px-3 py-2">{status.preview}</p> : null}
                <div className="flex gap-2">
                  {status.preview ? (
                    <Button variant="primary" onClick={() => chat.sendRedacted(activeId)}>
                      Send redacted
                    </Button>
                  ) : (
                    <Button variant="primary" onClick={() => chat.redact(activeId)}>
                      Redact
                    </Button>
                  )}
                  <Button onClick={() => chat.discard(activeId)}>Do not send</Button>
                </div>
              </div>
            ) : null}
            {activeId && status?.state === 'error' ? <ErrorNote error={status.message} onRetry={() => chat.retry(activeId)} /> : null}
            {activeId && unanswered && !status ? <ErrorNote error="No reply was received for this message." onRetry={() => chat.retry(activeId)} /> : null}
            <div ref={end} />
          </div>
        </div>
        {live.snapshot ? (
          <IntelligencePanel
            snapshot={live.snapshot}
            connection={live.connection}
            mode={panelMode}
            onMode={mode}
            tab={panelTab}
            onTab={setPanelTab}
            step={step}
            onStep={setSelectedStep}
          />
        ) : null}
      </div>

      <ChatComposer
        activeId={activeId}
        setActiveId={setActiveId}
        executionId={executionId}
        inputRef={composer}
        onSent={() => {
          setFocusId(null);
          setSelectedStep(null);
          if (panelMode === 'max') setPanelMode('normal');
        }}
      />
    </div>
  );
}
