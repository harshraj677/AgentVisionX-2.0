'use client';
/** The message composer: "+" menu (files, tools), text, Voice and Send. Typed and spoken messages are submitted through the
 *  same chat provider, so the server's privacy gate, router, agents, cancellation and history all apply. Voice only
 *  fills the text box (or sends it, if auto-send is on); spoken commands about an execution are answered from real data. */
import { ArrowUp, Check, Code2, FileText, LoaderCircle, Mic, Plus, Square, Volume2, VolumeX, X } from 'lucide-react';
import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';

import type { AgentId } from '@/types/agents';
import type { DocumentInfo } from '@/types/documents';

import { useChat } from '~/lib/chat';
import { CODE_ACCEPT, DOCUMENT_ACCEPT, MAX_ATTACHMENTS, extensionOf, fence, readCode, uploadDocument, validateFile, documents, type AttachmentKind } from '~/lib/documents';
import { listen, recognitionSupported, speak, stopSpeaking, type Listener } from '~/lib/speech';
import { runIntent } from '~/lib/voice-actions';
import { speakable } from '~/lib/voice-answers';
import { interpret } from '~/lib/voice-intents';

import { AttachmentMenu, type ToolMode } from './attachment-menu';
import { Button } from './ui';
import { Wave } from './voice-wave';

interface Attachment {
  id: string;
  name: string;
  size: number;
  kind: AttachmentKind;
  state: 'uploading' | 'ready' | 'review' | 'error';
  progress: number;
  doc?: DocumentInfo;
  text?: string;
  error?: string;
  cancel?: () => void;
}

const MODE_AGENTS: Record<ToolMode, AgentId[] | undefined> = { auto: undefined, search: ['search'], research: ['research'] };
const MODE_LABEL: Record<ToolMode, string> = { auto: '', search: 'Web search', research: 'Deep research' };
const makeId = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;
const size = (n: number) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / (1024 * 1024)).toFixed(1)} MB`);
const REASON: Record<string, string> = { document_no_text: 'No readable text (scanned PDFs are not supported).', document_encrypted: 'Password-protected PDFs are not supported.' };

function usePref(key: string, initial: boolean): [boolean, (v: boolean) => void] {
  const [value, setValue] = useState(initial);
  useEffect(() => {
    try {
      const stored = localStorage.getItem(key);
      if (stored !== null) setValue(stored === '1');
    } catch {
      // Preferences just are not kept.
    }
  }, [key]);
  return [
    value,
    (v) => {
      setValue(v);
      try {
        localStorage.setItem(key, v ? '1' : '0');
      } catch {
        // ignored
      }
    },
  ];
}

interface Props {
  activeId: string | null;
  setActiveId: (id: string | null) => void;
  executionId: string | undefined;
  /** Called after a message is sent, so the page can leave step inspection and follow the new run. */
  onSent: () => void;
  /** False while another view (step inspection) replaces Chat: voice stops, attachments and text are kept. */
  visible: boolean;
  inputRef: RefObject<HTMLTextAreaElement | null>;
}

export function ChatComposer({ activeId, setActiveId, executionId, onSent, visible, inputRef }: Props) {
  const chat = useChat();
  const conversation = chat.conversations.find((c) => c.id === activeId);
  const status = chat.statusOf(activeId);
  const sending = status?.state === 'sending';
  const [draft, setDraft] = useState('');
  const [menu, setMenu] = useState(false);
  const [mode, setMode] = useState<ToolMode>('auto');
  const [files, setFiles] = useState<Attachment[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [voiceOn, setVoiceOn] = useState(false);
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [interim, setInterim] = useState('');
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [localBusy, setLocalBusy] = useState(false);
  const [auto, setAuto] = usePref('agentvision.voice.auto', false);
  const autoRef = useRef(auto);
  autoRef.current = auto;
  const [speakReplies, setSpeakReplies] = usePref('agentvision.voice.speak', true);
  const docInput = useRef<HTMLInputElement>(null);
  const codeInput = useRef<HTMLInputElement>(null);
  const listener = useRef<Listener | null>(null);
  const fromVoice = useRef(false);
  const voiceTurn = useRef<{ id: string; after: number } | null>(null);
  const spokenId = useRef<string | null>(null);
  const draftRef = useRef('');
  const submitRef = useRef<(text?: string) => void>(() => {});
  const speakRef = useRef(true);
  draftRef.current = draft;
  speakRef.current = speakReplies;

  const busyUploads = files.some((f) => f.state === 'uploading');
  const patchFile = (id: string, p: Partial<Attachment>) => setFiles((all) => all.map((f) => (f.id === id ? { ...f, ...p } : f)));

  const say = useCallback((text: string) => {
    if (speakRef.current && speak(speakable(text), () => setSpeaking(false))) setSpeaking(true);
  }, []);
  const halt = useCallback(() => {
    listener.current?.abort();
    listener.current = null;
    setListening(false);
    stopSpeaking();
    setSpeaking(false);
  }, []);
  useEffect(() => halt, [halt]);
  useEffect(() => {
    if (!visible) halt();
  }, [visible, halt]);
  useEffect(() => {
    if (!speakReplies) {
      stopSpeaking();
      setSpeaking(false);
    }
  }, [speakReplies]);

  // The reply to a spoken question is read out when it arrives.
  const last = conversation?.messages.at(-1);
  useEffect(() => {
    const turn = voiceTurn.current;
    if (turn && last && last.role === 'assistant' && !last.note && conversation?.id === turn.id && last.createdAt >= turn.after && spokenId.current !== last.id) {
      spokenId.current = last.id;
      voiceTurn.current = null;
      say(last.content);
    } else if (turn && status?.state === 'error') voiceTurn.current = null;
  }, [last, conversation?.id, status?.state, say]);

  useEffect(() => {
    const box = inputRef.current;
    if (box) {
      box.style.height = 'auto';
      box.style.height = `${Math.min(box.scrollHeight, 160)}px`;
    }
  }, [draft, inputRef]);

  function addFiles(list: FileList | null, kind: AttachmentKind) {
    if (!list) return;
    setNotice(null);
    for (const file of Array.from(list)) {
      if (files.length + 1 > MAX_ATTACHMENTS) return setNotice(`Up to ${MAX_ATTACHMENTS} attachments per message.`);
      const problem = validateFile(file, kind);
      if (problem) {
        setNotice(problem);
        continue;
      }
      const id = makeId();
      const base: Attachment = { id, name: file.name, size: file.size, kind, state: 'uploading', progress: 0 };
      if (kind === 'code') {
        setFiles((all) => [...all, base]);
        readCode(file).then(
          (text) => patchFile(id, { state: 'ready', text }),
          (e: Error) => patchFile(id, { state: 'error', error: e.message }),
        );
      } else {
        const upload = uploadDocument(file, (p) => patchFile(id, { progress: p }));
        setFiles((all) => [...all, { ...base, cancel: upload.cancel }]);
        upload.promise.then(
          (doc) =>
            patchFile(id, {
              doc,
              progress: 1,
              state: doc.status === 'ready' ? 'ready' : doc.status === 'needs_review' ? 'review' : 'error',
              error: doc.status === 'failed' ? (REASON[doc.error_code ?? ''] ?? 'The document could not be processed.') : undefined,
            }),
          (e: Error) => patchFile(id, { state: 'error', error: e.message }),
        );
      }
    }
  }

  function remove(f: Attachment) {
    f.cancel?.();
    if (f.doc) void documents.remove(f.doc.id);
    setFiles((all) => all.filter((x) => x.id !== f.id));
  }

  async function review(f: Attachment, decision: 'confirm' | 'redact') {
    patchFile(f.id, { state: 'uploading' });
    try {
      const doc = await documents.decide(f.doc!.id, decision);
      patchFile(f.id, { doc, state: doc.status === 'ready' ? 'ready' : doc.status === 'needs_review' ? 'review' : 'error', error: doc.status === 'failed' ? 'The document could not be processed.' : undefined });
    } catch (e) {
      patchFile(f.id, { state: 'review' });
      setNotice(e instanceof Error ? e.message : 'The privacy decision failed.');
    }
  }

  async function submit(override?: string) {
    const raw = (override ?? draftRef.current).trim();
    const codes = files.filter((f) => f.kind === 'code');
    const docs = files.filter((f) => f.kind === 'document');
    if ((!raw && !files.length) || sending || localBusy) return;
    if (busyUploads) return setNotice('Wait for the uploads to finish.');
    if (files.some((f) => f.state === 'review')) return setNotice('Review the privacy findings on the document first, or remove it.');
    if (files.some((f) => f.state === 'error')) return setNotice('Remove the attachment that failed, then send.');
    if (docs.length && codes.length) return setNotice('Attach either documents or code files in one message, not both.');
    setNotice(null);

    // A spoken command about an execution is answered from its real data instead of being sent to the agents.
    if (fromVoice.current && !files.length) {
      const intent = interpret(raw);
      if (intent.kind !== 'ask') {
        setDraft('');
        setInterim('');
        fromVoice.current = false;
        if (intent.kind === 'stop_speaking') return void (stopSpeaking(), setSpeaking(false));
        if (intent.kind === 'clear') return void (setActiveId(null), onSent());
        setLocalBusy(true);
        try {
          const ids = (conversation?.messages ?? []).map((m) => m.executionId).filter((x, i, all): x is string => !!x && all.indexOf(x) === i);
          const answer = await runIntent(intent, { executionId, executionIds: ids, runningId: status?.executionId });
          if (answer) {
            setActiveId(chat.note(activeId, raw, answer));
            say(answer);
          }
        } catch (e) {
          setVoiceError(`That did not work: ${e instanceof Error ? e.message : 'something went wrong.'}`);
        } finally {
          setLocalBusy(false);
        }
        return;
      }
    }

    let text = raw || (codes.length ? 'Explain this code and point out any problems.' : 'Summarize this document.');
    if (codes.length) text += `\n\n${codes.map((c) => fence(c.name, c.text ?? '')).join('\n\n')}`;
    if (text.length > 7800) return setNotice('The message and code together are too long. Remove a file or shorten the text.');
    const id = chat.send(activeId, text, {
      agents: docs.length ? undefined : MODE_AGENTS[mode],
      documents: docs.length ? docs.map((d) => ({ id: d.doc!.id, filename: d.name })) : undefined,
    });
    if (fromVoice.current) voiceTurn.current = { id, after: Date.now() };
    fromVoice.current = false;
    setDraft('');
    setInterim('');
    setFiles([]);
    setMode('auto');
    setActiveId(id);
    onSent();
  }
  submitRef.current = (t) => void submit(t);

  function toggleVoice() {
    setVoiceOn(true);
    if (listening) return listener.current?.stop();
    stopSpeaking();
    setSpeaking(false);
    setVoiceError(null);
    setInterim('');
    const started = listen({
      onInterim: setInterim,
      onFinal: (t) => {
        fromVoice.current = true;
        const text = [draftRef.current.trim(), t].filter(Boolean).join(' ');
        setInterim('');
        if (autoRef.current) submitRef.current(text);
        else {
          setDraft(text);
          inputRef.current?.focus();
        }
      },
      onError: (m) => setVoiceError(m),
      onEnd: () => setListening(false),
    });
    if (!started) return setVoiceError('Voice input is not supported in this browser. Type your message instead.');
    listener.current = started;
    setListening(true);
  }

  const lastReply = [...(conversation?.messages ?? [])].reverse().find((m) => m.role === 'assistant');
  const thinking = localBusy || (sending && voiceTurn.current !== null);
  const canListen = recognitionSupported();

  return (
    <div hidden={!visible} data-testid="composer" className="shrink-0 border-t border-line bg-panel px-4 py-3 lg:px-8">
      <input ref={docInput} type="file" accept={DOCUMENT_ACCEPT} multiple hidden aria-label="Choose documents" onChange={(e) => (addFiles(e.target.files, 'document'), (e.target.value = ''))} />
      <input ref={codeInput} type="file" accept={CODE_ACCEPT} multiple hidden aria-label="Choose code files" onChange={(e) => (addFiles(e.target.files, 'code'), (e.target.value = ''))} />
      <div className="relative rounded-2xl border border-line bg-panel shadow-sm focus-within:border-accent/60">
        {menu ? <AttachmentMenu mode={mode} onMode={setMode} onPickDocuments={() => docInput.current?.click()} onPickCode={() => codeInput.current?.click()} onClose={() => setMenu(false)} /> : null}

        {mode !== 'auto' || files.length || notice ? (
          <div className="flex flex-wrap items-center gap-2 px-3 pt-3">
            {mode !== 'auto' ? (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-accent-soft px-2.5 py-1 text-xs font-medium text-accent">
                {MODE_LABEL[mode]}
                <button type="button" aria-label={`Turn off ${MODE_LABEL[mode]}`} onClick={() => setMode('auto')}>
                  <X className="size-3" />
                </button>
              </span>
            ) : null}
            {files.map((f) => (
              <span key={f.id} className={`inline-flex max-w-full items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs ${f.state === 'error' ? 'border-bad/50 text-bad' : 'border-line'}`}>
                {f.state === 'uploading' ? <LoaderCircle aria-hidden className="size-3.5 animate-spin text-accent" /> : f.kind === 'code' ? <Code2 aria-hidden className="size-3.5 text-muted" /> : <FileText aria-hidden className="size-3.5 text-muted" />}
                <span className="max-w-40 truncate font-medium" title={f.name}>
                  {f.name}
                </span>
                <span className="text-muted">
                  {f.state === 'uploading' ? (f.kind === 'document' ? `Uploading ${Math.round(f.progress * 100)}%` : 'Reading…') : f.state === 'ready' ? size(f.size) : f.state === 'review' ? 'Needs privacy review' : f.error}
                </span>
                {f.state === 'review' ? (
                  <>
                    <button type="button" className="font-medium text-accent" onClick={() => void review(f, 'redact')}>
                      Redact
                    </button>
                    {f.doc?.privacy.required_action !== 'redact' ? (
                      <button type="button" className="font-medium text-accent" onClick={() => void review(f, 'confirm')}>
                        Keep as is
                      </button>
                    ) : null}
                  </>
                ) : null}
                <button type="button" aria-label={`Remove ${f.name}`} onClick={() => remove(f)}>
                  <X className="size-3" />
                </button>
              </span>
            ))}
            {notice ? (
              <span role="alert" className="text-xs text-bad">
                {notice}
              </span>
            ) : null}
          </div>
        ) : null}

        {voiceOn ? (
          <div data-testid="voice-bar" className="mx-3 mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-subtle px-3 py-1.5 text-xs">
            <span className="flex items-center gap-2" role="status" aria-live="polite" data-testid="voice-status">
              {listening ? <Wave tone="listening" /> : speaking ? <Wave tone="speaking" /> : thinking ? <LoaderCircle aria-hidden className="size-4 animate-spin text-accent" /> : <Mic aria-hidden className="size-4 text-muted" />}
              <span className={voiceError ? 'text-bad' : ''}>
                {voiceError ?? (listening ? 'Listening…' : thinking ? 'Thinking…' : speaking ? 'Speaking…' : canListen ? 'Voice is ready. Press Voice and speak.' : 'Voice input is not available in this browser.')}
              </span>
            </span>
            {interim ? (
              <span className="min-w-0 flex-1 truncate font-medium" data-testid="voice-interim">
                {interim}
              </span>
            ) : (
              <span className="flex-1" />
            )}
            {voiceError && canListen ? (
              <button type="button" className="font-medium text-accent" onClick={toggleVoice}>
                Try again
              </button>
            ) : null}
            <label className="flex items-center gap-1.5">
              <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> Auto-send
            </label>
            <button type="button" className="flex items-center gap-1" aria-pressed={!speakReplies} onClick={() => setSpeakReplies(!speakReplies)}>
              {speakReplies ? <Volume2 className="size-3.5" /> : <VolumeX className="size-3.5" />} {speakReplies ? 'Mute' : 'Unmute'}
            </button>
            {speaking ? (
              <button type="button" className="flex items-center gap-1" onClick={() => (stopSpeaking(), setSpeaking(false))}>
                <Square className="size-3" /> Stop speaking
              </button>
            ) : null}
            {!speaking && lastReply && speakReplies ? (
              <button type="button" className="text-accent" onClick={() => say(lastReply.content)}>
                Replay response
              </button>
            ) : null}
            <button type="button" aria-label="Close voice" onClick={() => (halt(), setVoiceOn(false), setVoiceError(null), setInterim(''))}>
              <X className="size-3.5" />
            </button>
          </div>
        ) : null}

        <div className="flex items-end gap-2 p-2">
          <button type="button" data-menu-trigger aria-label="Attachments and tools" aria-haspopup="menu" aria-expanded={menu} onClick={() => setMenu((v) => !v)} className="flex size-9 shrink-0 items-center justify-center rounded-full text-muted hover:bg-subtle hover:text-ink">
            <Plus className="size-5" />
          </button>
          <textarea
            ref={inputRef}
            aria-label="Message"
            rows={1}
            value={draft}
            onChange={(e) => (setDraft(e.target.value), e.target.value === '' && (fromVoice.current = false))}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                void submit();
              }
            }}
            placeholder="Ask anything. Enter to send, Shift+Enter for a new line."
            className="max-h-40 min-h-9 flex-1 resize-none bg-transparent px-1 py-1.5 outline-none"
          />
          <Button variant="secondary" className="shrink-0 !rounded-full" aria-pressed={listening} aria-label={listening ? 'Stop listening' : 'Voice'} onClick={toggleVoice}>
            <Mic className={`size-4 ${listening ? 'text-accent' : ''}`} /> <span className="hidden sm:inline">{listening ? 'Stop' : 'Voice'}</span>
          </Button>
          <Button type="button" variant="primary" className="shrink-0 !rounded-full" aria-label="Send" disabled={(!draft.trim() && !files.length) || sending || busyUploads || localBusy} onClick={() => void submit()}>
            {sending ? <Check className="size-4 opacity-0" /> : <ArrowUp className="size-4" />} <span className="hidden sm:inline">Send</span>
          </Button>
        </div>
      </div>
    </div>
  );
}
