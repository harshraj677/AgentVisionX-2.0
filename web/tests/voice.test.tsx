// Voice agent tests. MOCKED: browser speech (SpeechRecognition / speechSynthesis) and the backend are stubs; the execution
// snapshots are recordings from the real orchestrator with a fake AI model. No real microphone, speech service or provider.
import { readFileSync } from 'node:fs';
import path from 'node:path';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, test, vi } from 'vitest';

import type { ExecutionSnapshot } from '@/types/execution';

import { Activity } from '~/components/activity';
import { ChatProvider } from '~/lib/chat';
import { interpret } from '~/lib/voice-intents';
import { describeAgent, describeEvaluation, describeErrors, describeSlowest, describeSources, describeStatus, describeSteps, describeTokens, describeQuality, speakable, summarizeToday } from '~/lib/voice-answers';

const replace = vi.fn();
vi.mock('next/navigation', () => ({ usePathname: () => '/chat', useParams: () => ({}), useRouter: () => ({ replace }), useSearchParams: () => new URLSearchParams(location.search) }));

const load = (name: string) => JSON.parse(readFileSync(path.resolve(__dirname, `../../mobile/tests/fixtures/execution-${name}.json`), 'utf8'));
const done = load('agents-success').final as ExecutionSnapshot;
const failed = load('agents-failure').final as ExecutionSnapshot;
const running = { ...done, status: 'running', completed_at: null, duration_ms: null, result: null, nodes: done.nodes.map((n, i) => (i === 4 ? { ...n, status: 'running', completed_at: null, duration_ms: null } : n)) } as ExecutionSnapshot;
const answerText = (done.result as { response: string }).response;

// ---- pure parts -------------------------------------------------------------------------------------------------------

describe('voice commands', () => {
  test.each([
    ['Search for the latest AI developments.', 'ask'],
    ['Research the top five AI frameworks and compare them.', 'ask'],
    ['What are tokens in NLP?', 'ask'],
    ['What is happening in AI news?', 'ask'],
    ['Explain what the Search Agent did.', 'agent'],
    ['Show me the execution steps', 'steps'],
    ['Which agent took the most time?', 'slowest'],
    ['Evaluate the quality of the last response.', 'evaluate'],
    ["Summarize today's executions", 'summary_today'],
    ['Why did the previous execution fail?', 'errors'],
    ['What is happening now?', 'status'],
    ['Which step is currently running?', 'status'],
    ['How many tokens were used?', 'tokens'],
    ['What sources were found?', 'sources'],
    ['Was the quality check successful?', 'quality'],
    ['Cancel that', 'cancel'],
    ['Stop', 'stop_speaking'],
    ['Clear the conversation', 'clear'],
    ['Run an evaluation', 'datasets'],
  ])('%s -> %s', (text, kind) => expect(interpret(text).kind).toBe(kind));

  test('references and agent names are understood', () => {
    expect(interpret('Why did the previous execution fail?')).toMatchObject({ kind: 'errors', ref: 'previous' });
    expect(interpret('Show the Search Agent output')).toMatchObject({ kind: 'agent', agent: 'search' });
    expect(interpret('Show the agent output')).toMatchObject({ kind: 'agent', agent: null });
  });
});

describe('answers come only from the execution data', () => {
  test('steps, slowest agent, tokens, sources, quality, agent detail', () => {
    expect(describeSteps(done)).toContain('Writing Agent');
    const timed = done.nodes.filter((n) => n.agent_id && n.duration_ms != null);
    const slowest = timed.reduce((a, b) => (b.duration_ms! > a.duration_ms! ? b : a));
    expect(describeSlowest(done)).toContain(slowest.name);
    expect(describeTokens(done)).toMatch(/tokens/);
    expect(describeSources(done)).toMatch(/source/);
    expect(describeQuality(done)).toMatch(/Quality Agent|unverified/);
    expect(describeAgent(done, 'writing')).toContain('Writing Agent');
    expect(describeStatus(running)).toMatch(/running now/);
  });

  test('missing data is called unavailable, never zero; failures are explained', () => {
    const noUsage = { ...done, usage: null, result: { ...(done.result as object), usage: { input_tokens: null, output_tokens: null, total_tokens: null, source: 'unavailable' } }, nodes: done.nodes.map((n) => ({ ...n, usage: null })) } as ExecutionSnapshot;
    expect(describeTokens(noUsage)).toBe('Token usage is unavailable for this execution.');
    expect(describeErrors(failed)).toContain(failed.error!.message);
    expect(describeAgent(failed, 'quality')).toMatch(/not part of this execution|skipped|cancelled|failed/);
  });

  test('today summary counts only today and reports unknown tokens honestly', () => {
    const now = new Date('2026-12-09T12:00:00');
    const row = (status: string, at: string, tokens: number | null) => ({ execution_id: at + status, workflow: 'agents', query: null, status, created_at: at, duration_ms: 2000, agents: [], category: null, usage: tokens == null ? null : { input_tokens: 1, output_tokens: 1, total_tokens: tokens, source: 'provider' }, error: null, source: 'api' }) as never;
    const text = summarizeToday([row('completed', '2026-12-09T09:00:00', 10), row('failed', '2026-12-09T10:00:00', null), row('completed', '2026-12-01T10:00:00', 99)], now);
    expect(text).toContain('2 executions today: 1 completed, 1 failed');
    expect(text).toContain('10 tokens reported across 1 execution');
    expect(summarizeToday([], now)).toBe('There are no executions recorded today.');
  });

  test('an evaluation is described as a model opinion, and only what the server returned', () => {
    const text = describeEvaluation({ position: 0, question: 'q', expected: '', execution_id: 'x', status: 'completed', response: 'r', error: null, duration_ms: 1500, total_tokens: 3, agents: [], must_include_total: 0, must_include_found: null, missing_phrases: [], reference_term_overlap: null, source_count: 2, cited_source_count: 1, invalid_citations: 0, quality_agent_status: 'approved', judgement: { relevance: 4, factual_consistency: null, completeness: 3, citation_quality: 5, rationale: 'Fine.' }, judgement_error: null });
    expect(text).toContain('relevance 4');
    expect(text).toContain('factual consistency not judged');
    expect(text).toContain('an opinion, not a measure of accuracy');
  });

  test('speech strips markdown, code and citation markers', () => {
    expect(speakable('## Title\n**Bold** [1] see [link](http://x.test)\n```js\ncode\n```')).toBe('Title Bold see link code block omitted.');
  });
});

// ---- the component ----------------------------------------------------------------------------------------------------

class FakeRecognition {
  static last: FakeRecognition | null = null;
  lang = '';
  continuous = false;
  interimResults = false;
  onresult: ((e: unknown) => void) | null = null;
  onerror: ((e: { error: string }) => void) | null = null;
  onend: (() => void) | null = null;
  start = vi.fn();
  stop = vi.fn(() => this.onend?.());
  abort = vi.fn();
  constructor() {
    FakeRecognition.last = this;
  }
  say(text: string, final: boolean) {
    this.onresult?.({ resultIndex: 0, results: [{ isFinal: final, 0: { transcript: text } }] });
  }
}
const spoken: string[] = [];
const cancelSpeech = vi.fn();

beforeAll(() => {
  globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
  Element.prototype.scrollIntoView = () => {};
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  spoken.length = 0;
  cancelSpeech.mockClear();
  FakeRecognition.last = null;
});

function stubSpeech(recognition = true) {
  if (recognition) vi.stubGlobal('webkitSpeechRecognition', FakeRecognition);
  vi.stubGlobal('SpeechSynthesisUtterance', class { onend: (() => void) | null = null; onerror: (() => void) | null = null; constructor(public text: string) {} });
  Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: { cancel: cancelSpeech, speak: (u: { text: string }) => void spoken.push(u.text) } });
}

type Route = (url: URL, init?: RequestInit) => [number, unknown] | undefined;
function stubApi(...routes: Route[]) {
  const calls: { url: URL; init?: RequestInit }[] = [];
  vi.stubGlobal('fetch', async (u: string, init?: RequestInit) => {
    const url = new URL(u);
    calls.push({ url, init });
    for (const route of routes) {
      const hit = route(url, init);
      if (hit) return { ok: hit[0] < 400, status: hit[0], json: async () => hit[1] };
    }
    return { ok: false, status: 404, json: async () => ({ error: { code: 'execution_not_found', message: 'gone' } }) };
  });
  return calls;
}
const list = (...rows: ExecutionSnapshot[]) => (url: URL) =>
  url.pathname === '/api/executions' && !url.search.includes('x') ? ([200, { executions: rows.map((s) => ({ execution_id: s.execution_id, workflow: 'agents', query: s.query, status: s.status, created_at: s.created_at, duration_ms: s.duration_ms, agents: [], category: null, usage: s.usage, error: null, source: 'api' })), ttl_seconds: 1, total: rows.length, persisted: true, retention_days: null }] as [number, unknown]) : undefined;
const one = (s: ExecutionSnapshot): Route => (url) => (url.pathname === `/api/executions/${s.execution_id}` ? [200, s] : undefined);

import ChatPage from '~/app/chat/page';

const mount = (userId = 'voice') => render(<QueryClientProvider client={new QueryClient()}><ChatProvider userId={userId}><ChatPage /></ChatProvider></QueryClientProvider>);
const voice = () => screen.getByRole('button', { name: /^(Voice|Stop listening)$/ });
const box = () => screen.getByLabelText('Message') as HTMLTextAreaElement;
const send = () => fireEvent.click(screen.getByRole('button', { name: 'Send' }));
const typeText = (text: string) => fireEvent.change(box(), { target: { value: text } });
const posts = (calls: { url: URL; init?: RequestInit }[], path = '/api/executions') => calls.filter((c) => c.url.pathname === path && c.init?.method === 'POST');
const startRun: Route = (url, init) => (url.pathname === '/api/executions' && init?.method === 'POST' ? [200, done] : undefined);
const speakInto = (text: string, final = true) => {
  act(() => FakeRecognition.last!.say(text, final));
  if (final) act(() => FakeRecognition.last!.onend?.());
};

describe('composer layout and history', () => {
  test('Voice sits directly beside Send; New conversation and History are in the header row', () => {
    stubSpeech();
    stubApi();
    mount();
    expect(voice().parentElement).toBe(screen.getByRole('button', { name: 'Send' }).parentElement);
    expect(screen.queryByRole('region', { name: 'Conversations' })).toBeNull(); // no history side panel
    expect(screen.getByRole('button', { name: /New conversation/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Conversation history' })).toBeTruthy();
  });

  test('History is a searchable popover that reopens a conversation; New conversation starts a fresh one', async () => {
    stubSpeech();
    stubApi(startRun, one(done));
    mount();
    typeText('Compare TLS versions');
    send();
    await waitFor(() => expect(document.querySelector('article')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /New conversation/ }));
    expect(screen.queryByTestId('conversation')!.textContent).toContain('What would you like to work on?');
    fireEvent.click(screen.getByRole('button', { name: 'Conversation history' }));
    expect(screen.getByRole('region', { name: 'Conversations' })).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Search conversations'), { target: { value: 'zzz' } });
    expect(screen.getByText('No conversation matches.')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Search conversations'), { target: { value: 'tls' } });
    fireEvent.click(screen.getByRole('button', { name: 'Compare TLS versions' }));
    await waitFor(() => expect(screen.getByTestId('conversation').textContent).toContain('Compare TLS versions'));
    expect(screen.queryByRole('region', { name: 'Conversations' })).toBeNull();
  });
});

describe('the + menu', () => {
  test('opens above the composer, closes on Escape and on an outside click, and offers images and stored documents', () => {
    stubSpeech();
    stubApi();
    mount();
    fireEvent.click(screen.getByRole('button', { name: 'Attachments and tools' }));
    expect(screen.getByRole('menu')).toBeTruthy();
    const image = screen.getByRole('menuitem', { name: /Add photos and images/ });
    expect(image.hasAttribute('disabled')).toBe(false);
    expect(image.textContent).toContain('OCR');
    expect(screen.getByRole('menuitem', { name: /Your documents/ })).toBeTruthy();
    expect(screen.getByRole('menuitem', { name: /Prompt tools/ }).getAttribute('href')).toBe('/playground');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Attachments and tools' }));
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole('menu')).toBeNull();
  });

  test('Web search and Deep research run the real Search and Research agents through the same workflow', async () => {
    stubSpeech();
    const calls = stubApi(startRun, one(done));
    mount();
    for (const [item, agents, chip] of [['Web search', ['search'], 'Web search'], ['Deep research', ['research'], 'Deep research']] as const) {
      fireEvent.click(screen.getByRole('button', { name: 'Attachments and tools' }));
      fireEvent.click(screen.getByRole('menuitem', { name: new RegExp(item) }));
      expect(screen.getByRole('button', { name: `Turn off ${chip}` })).toBeTruthy();
      typeText(`Find news about ${item}`);
      send();
      await waitFor(() => expect(posts(calls).length).toBe(agents[0] === 'search' ? 1 : 2));
      expect(JSON.parse(posts(calls).at(-1)!.init!.body as string).agents.agents).toEqual(agents);
      await waitFor(() => expect(screen.queryByRole('status', { name: '' })).toBeNull());
    }
    typeText('A plain question');
    send();
    await waitFor(() => expect(posts(calls).length).toBe(3));
    expect(JSON.parse(posts(calls).at(-1)!.init!.body as string).agents.agents).toBeUndefined(); // the router decides
  });
});

describe('attachments', () => {
  const choose = (label: string, files: File[]) => fireEvent.change(screen.getByLabelText(label), { target: { files } });

  test('unsupported and oversized files are rejected before anything is sent', () => {
    stubSpeech();
    const calls = stubApi();
    mount();
    choose('Choose documents', [new File(['MZ'], 'virus.exe')]);
    expect(screen.getByRole('alert').textContent).toContain('only PDF, DOCX, TXT, PNG, JPG and WEBP');
    choose('Choose code files', [new File(['x'], 'photo.png')]);
    expect(screen.getByRole('alert').textContent).toContain('not supported');
    choose('Choose documents', [new File([new Uint8Array(11 * 1024 * 1024)], 'big.pdf')]);
    expect(screen.getByRole('alert').textContent).toContain('larger than 10 MB');
    expect(screen.queryByRole('button', { name: /^Remove/ })).toBeNull();
    expect(calls).toHaveLength(0);
  });

  test('a code file is included in the message (so it passes the same privacy check) and can be removed first', async () => {
    stubSpeech();
    const calls = stubApi(startRun, one(done));
    mount();
    choose('Choose code files', [new File(['def add(a, b):\n    return a + b\n'], 'add.py')]);
    expect(await screen.findByText('add.py')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Remove add.py' }));
    expect(screen.queryByText('add.py')).toBeNull();
    choose('Choose code files', [new File(['def add(a, b):\n    return a + b\n'], 'add.py')]);
    await screen.findByText('add.py');
    typeText('Review this');
    await waitFor(() => expect((screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement).disabled).toBe(false));
    send();
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    const query = JSON.parse(posts(calls)[0].init!.body as string).agents.query as string;
    expect(query).toContain('Review this');
    expect(query).toContain('File: add.py');
    expect(query).toContain('return a + b');
    expect(screen.queryByText('add.py', { selector: 'span' })).toBeNull(); // chips cleared after sending
  });

  const info = { id: 'doc_1', filename: 'notes.pdf', file_type: 'pdf', size_bytes: 2048, page_count: 3, char_count: 99, status: 'ready', error_code: null, privacy: { required_action: 'none', decision: 'not_required', categories: {} }, embedding_model: 'm', chunk_count: 2, uploaded_at: null, processed_at: null, stage: 'ready', progress: { done: 3, total: 3 }, ocr_pages: [2], failed_pages: [], usable: true };
  const references = { documents: [{ id: 'doc_1', filename: 'notes.pdf', page_count: 3 }], selection: 'similarity', complete: false, evidence_status: 'cited', invalid_citations_removed: 0, passages: [{ ref: 'D1', document_id: 'doc_1', filename: 'notes.pdf', page_number: 2, extraction_method: 'ocr', excerpt: 'TLS 1.3 removes RSA', flags: [], cited: true }] };
  const docRun = { ...done, result: { ...(done.result as object), response: 'TLS 1.3 removes RSA key exchange [D1].', document_references: references, model_fallbacks: [{ agent: 'writing', provider: 'deepseek', model: 'ds', reason: 'provider_timeout' }] } } as unknown as ExecutionSnapshot;

  /** An upload that waits until the test answers it. */
  function fakeUploads() {
    const instances: { headers: Record<string, string>; url: string; upload: { onprogress: ((e: unknown) => void) | null }; aborted: boolean; answer: (status: number, body: unknown) => void }[] = [];
    class FakeXhr {
      upload: { onprogress: ((e: unknown) => void) | null } = { onprogress: null };
      headers: Record<string, string> = {};
      url = '';
      status = 0;
      responseText = '';
      aborted = false;
      onload: (() => void) | null = null;
      onabort: (() => void) | null = null;
      open = (_method: string, url: string) => void (this.url = url);
      setRequestHeader = (k: string, v: string) => void (this.headers[k] = v);
      send() {}
      abort() {
        this.aborted = true;
        this.onabort?.();
      }
      answer(status: number, body: unknown) {
        this.status = status;
        this.responseText = JSON.stringify(body);
        act(() => this.onload?.());
      }
      constructor() {
        instances.push(this);
      }
    }
    vi.stubGlobal('XMLHttpRequest', FakeXhr);
    return instances;
  }

  test('a document is uploaded with progress; its question is an agents execution naming it, with page references, and follow-ups keep it', async () => {
    stubSpeech();
    const uploads = fakeUploads();
    const calls = stubApi((url, init) => (url.pathname === '/api/executions' && init?.method === 'POST' ? [200, docRun] : undefined), one(docRun));
    mount();
    choose('Choose documents', [new File(['%PDF-1.4 hello'], 'notes.pdf')]);
    await screen.findByText('notes.pdf');
    await waitFor(() => expect(uploads).toHaveLength(1));
    expect(uploads[0].url).toContain('/api/documents?background=true');
    expect(uploads[0].headers['X-Document-Scope']).toMatch(/^[A-Za-z0-9_-]{32,}$/);
    act(() => uploads[0].upload.onprogress?.({ lengthComputable: true, loaded: 5, total: 10 }));
    expect(screen.getByText('Uploading 50%')).toBeTruthy();
    send(); // not allowed while uploading
    expect(posts(calls)).toHaveLength(0);
    uploads[0].answer(201, info);
    expect(await screen.findByText('3 pages · 1 KB · OCR used on 1')).toBeTruthy();
    typeText('What does it say about TLS 1.3?');
    send();
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(JSON.parse(posts(calls)[0].init!.body as string).agents).toMatchObject({ query: 'What does it say about TLS 1.3?', document_ids: ['doc_1'] });
    expect((posts(calls)[0].init!.headers as Record<string, string>)['X-Document-Scope']).toBe(uploads[0].headers['X-Document-Scope']);
    await waitFor(() => expect(document.querySelector('article')!.textContent).toContain('TLS 1.3 removes RSA key exchange'));
    const reply = document.querySelector('article')!.textContent!;
    expect(reply).toContain('notes.pdf, page 2 · OCR');
    expect(reply).toContain('Only part of the documents was read');
    expect(reply).toContain('A backup model was used: deepseek/ds (provider timeout)');

    typeText('And page 3?');
    send();
    await waitFor(() => expect(posts(calls)).toHaveLength(2));
    expect(JSON.parse(posts(calls)[1].init!.body as string).agents.document_ids).toEqual(['doc_1']);
    await waitFor(() => expect(document.querySelectorAll('article')).toHaveLength(2));
    fireEvent.click(screen.getByRole('button', { name: 'Detach notes.pdf' }));
    typeText('Something unrelated');
    send();
    await waitFor(() => expect(posts(calls)).toHaveLength(3));
    expect(JSON.parse(posts(calls)[2].init!.body as string).agents.document_ids).toBeUndefined();
    expect(calls.filter((c) => c.init?.method === 'DELETE')).toHaveLength(0); // detaching does not delete
  });

  test('server processing is shown page by page, can be cancelled, and blocks sending until done', async () => {
    stubSpeech();
    const uploads = fakeUploads();
    const working = { ...info, status: 'processing', stage: 'ocr', progress: { done: 1, total: 3 }, usable: false };
    const calls = stubApi((url, init) => (url.pathname === '/api/documents/doc_1' && init?.method !== 'DELETE' ? [200, working] : url.pathname === '/api/documents/doc_1' ? [200, {}] : undefined));
    mount();
    choose('Choose documents', [new File(['%PDF-1.4'], 'notes.pdf')]);
    await waitFor(() => expect(uploads).toHaveLength(1));
    uploads[0].answer(201, working);
    expect(await screen.findByText('Reading with OCR (page 2 of 3)')).toBeTruthy();
    typeText('Summarize');
    send();
    expect(posts(calls)).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Cancel notes.pdf' }));
    await waitFor(() => expect(calls.filter((c) => c.init?.method === 'DELETE')).toHaveLength(1));
    expect(screen.queryByText('notes.pdf')).toBeNull();
  });

  test('dropped images are previewed and uploaded; their text can be viewed', async () => {
    stubSpeech();
    const uploads = fakeUploads();
    stubApi((url) => (url.pathname === '/api/documents/doc_1/pages' ? [200, { document_id: 'doc_1', filename: 'receipt.png', total: 1, offset: 0, pages: [{ page_number: 1, method: 'ocr', confidence: 91.4, error_code: null, text: 'Total due 42.00' }] }] : undefined));
    mount();
    const files = [new File(['png-bytes'], 'receipt.png', { type: 'image/png' })];
    fireEvent.drop(window, { dataTransfer: { types: ['Files'], files } });
    expect(await screen.findByRole('img', { name: 'Preview of receipt.png' })).toBeTruthy();
    await waitFor(() => expect(uploads).toHaveLength(1));
    uploads[0].answer(201, { ...info, filename: 'receipt.png', file_type: 'png', page_count: 1 });
    fireEvent.click(await screen.findByRole('button', { name: 'View text' }));
    expect(await screen.findByText('Total due 42.00')).toBeTruthy();
    expect(screen.getByText('Page 1 · OCR · 91% word confidence')).toBeTruthy();
  });

  test('stored documents can be listed, attached without re-uploading, and deleted after confirming', async () => {
    stubSpeech();
    const calls = stubApi((url, init) => (url.pathname === '/api/documents' ? [200, { documents: [info] }] : url.pathname === '/api/documents/doc_1' && init?.method === 'DELETE' ? [200, {}] : undefined));
    mount();
    const open = () => {
      fireEvent.click(screen.getByRole('button', { name: 'Attachments and tools' }));
      fireEvent.click(screen.getByRole('menuitem', { name: /Your documents/ }));
    };
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Attach' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove notes.pdf' }));
    expect(calls.filter((c) => c.init?.method === 'DELETE')).toHaveLength(0);
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Delete notes.pdf' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm delete' }));
    expect(await screen.findByText('No documents are stored.')).toBeTruthy();
    expect(calls.filter((c) => c.init?.method === 'DELETE')).toHaveLength(1);
  });

  test('a failed upload is shown on the file and blocks sending', async () => {
    stubSpeech();
    class Failing {
      upload = { onprogress: null };
      status = 422;
      responseText = JSON.stringify({ error: { code: 'document_no_text', message: 'No usable text was found in the document.' } });
      onload: (() => void) | null = null;
      open() {}
      setRequestHeader() {}
      send() {
        queueMicrotask(() => this.onload?.());
      }
      abort() {}
    }
    vi.stubGlobal('XMLHttpRequest', Failing);
    stubApi();
    mount();
    choose('Choose documents', [new File(['%PDF-1.4'], 'scan.pdf')]);
    expect(await screen.findByText('No usable text was found in the document.')).toBeTruthy();
    typeText('hello');
    send();
    expect(screen.getByRole('alert').textContent).toContain('Remove the attachment that failed');
  });
});

describe('voice in the composer', () => {
  test('lifecycle: permission and listening state, live text, recognized text lands in the composer for review, then is sent normally', async () => {
    stubSpeech();
    const calls = stubApi(startRun, one(done));
    mount();
    fireEvent.click(voice());
    expect(FakeRecognition.last!.start).toHaveBeenCalled();
    expect(screen.getByTestId('voice-status').textContent).toBe('Listening…');
    act(() => FakeRecognition.last!.say('compare tls', false));
    expect(screen.getByTestId('voice-interim').textContent).toBe('compare tls');
    speakInto('Compare TLS 1.2 and 1.3', true);
    expect(box().value).toBe('Compare TLS 1.2 and 1.3');
    expect(posts(calls)).toHaveLength(0); // nothing is sent until the user confirms
    typeText('Compare TLS 1.2 and TLS 1.3');
    send();
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(JSON.parse(posts(calls)[0].init!.body as string).agents.query).toBe('Compare TLS 1.2 and TLS 1.3');
    await waitFor(() => expect(spoken).toHaveLength(1)); // the reply to a spoken question is read aloud
    expect(spoken[0]).toBe(speakable(answerText));
    expect(screen.getByTestId('voice-status').textContent).toBe('Speaking…');
  });

  test('auto-send submits the recognized text straight away', async () => {
    stubSpeech();
    const calls = stubApi(startRun, one(done));
    mount();
    fireEvent.click(voice());
    fireEvent.click(screen.getByLabelText('Auto-send'));
    speakInto('Search for the latest AI developments', true);
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(JSON.parse(posts(calls)[0].init!.body as string).agents.query).toBe('Search for the latest AI developments');
  });

  test('typed questions are never spoken; muting, stopping and replaying work', async () => {
    stubSpeech();
    stubApi(startRun, one(done));
    mount();
    typeText('Compare TLS');
    send();
    await waitFor(() => expect(document.querySelector('article')).toBeTruthy());
    expect(spoken).toHaveLength(0);
    fireEvent.click(voice());
    act(() => FakeRecognition.last!.onend?.());
    fireEvent.click(screen.getByRole('button', { name: 'Replay response' }));
    expect(spoken).toEqual([speakable(answerText)]);
    fireEvent.click(screen.getByRole('button', { name: /Stop speaking/ }));
    expect(cancelSpeech).toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: /^Mute/ }));
    expect(screen.queryByRole('button', { name: 'Replay response' })).toBeNull();
    expect(screen.getByRole('button', { name: /^Unmute/ })).toBeTruthy();
  });

  test('a spoken command about an execution is answered from real data; the same text typed goes to the agents', async () => {
    stubSpeech();
    const calls = stubApi(startRun, list(done), one(done));
    mount();
    fireEvent.click(voice());
    speakInto('Which agent took the most time?', true);
    send();
    await waitFor(() => expect(screen.getByTestId('conversation').textContent).toContain(describeSlowest(done)));
    expect(posts(calls)).toHaveLength(0); // answered locally from the execution, no new run
    expect(spoken).toEqual([describeSlowest(done)]);
    typeText('Which agent took the most time?');
    send();
    await waitFor(() => expect(posts(calls)).toHaveLength(1)); // typed: an ordinary question
  });

  test('voice evaluation calls the backend and reports only what it returned', async () => {
    stubSpeech();
    const evaluation = { position: 0, question: 'q', expected: '', execution_id: done.execution_id, status: 'completed', response: 'r', error: null, duration_ms: 1000, total_tokens: 5, agents: [], must_include_total: 0, must_include_found: null, missing_phrases: [], reference_term_overlap: null, source_count: 0, cited_source_count: null, invalid_citations: null, quality_agent_status: 'approved', judgement: { relevance: 4, factual_consistency: null, completeness: 4, citation_quality: null, rationale: 'Clear.' }, judgement_error: null };
    const calls = stubApi((url, init) => (url.pathname === `/api/evaluations/executions/${done.execution_id}` && init?.method === 'POST' ? [200, evaluation] : undefined), list(done), one(done));
    mount();
    fireEvent.click(voice());
    speakInto('Evaluate the last execution', true);
    send();
    await waitFor(() => expect(screen.getByTestId('conversation').textContent).toContain('relevance 4'));
    expect(calls.some((c) => c.url.pathname.startsWith('/api/evaluations/executions/'))).toBe(true);
  });

  test('microphone errors are explained and retried; an unsupported browser says so and typing still works', () => {
    stubSpeech();
    stubApi();
    mount();
    fireEvent.click(voice());
    act(() => FakeRecognition.last!.onerror?.({ error: 'not-allowed' }));
    expect(screen.getByTestId('voice-status').textContent).toContain('Microphone access was blocked');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(FakeRecognition.last!.start).toHaveBeenCalledTimes(1);
    cleanup();
    FakeRecognition.last = null;
    vi.unstubAllGlobals();
    stubSpeech(false);
    stubApi();
    mount();
    fireEvent.click(voice());
    expect(screen.getByTestId('voice-status').textContent).toContain('not supported in this browser');
    typeText('still works');
    expect(box().value).toBe('still works');
  });

  test('selecting a workflow step leaves the composer in place and keeps listening', async () => {
    stubSpeech();
    stubApi(startRun, one(done));
    mount();
    typeText('Compare TLS');
    send();
    await waitFor(() => expect(document.querySelector('article')).toBeTruthy());
    fireEvent.click(voice());
    fireEvent.click(await screen.findByRole('button', { name: /Query Input/ }));
    expect((screen.getByTestId('composer') as HTMLElement).hidden).toBe(false);
    expect(FakeRecognition.last!.abort).not.toHaveBeenCalled();
  });
});

describe('activity and agents', () => {
  test('one section holds history, replay, performance and agents as tabs', () => {
    stubApi(list(done), (url) => (url.pathname.startsWith('/api/usage') ? [200, { executions: [], agents: [], conversation_totals: null }] : undefined));
    render(<QueryClientProvider client={new QueryClient()}><Activity /></QueryClientProvider>);
    for (const name of ['Execution History', 'Replay', 'Agent Performance', 'Agents']) expect(screen.getByRole('tab', { name })).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: 'Replay' }));
    expect(replace).toHaveBeenCalledWith('/activity?tab=replay');
  });
});
