/** Chat attachments. Documents and images go through the documents API (upload, reading and OCR, privacy review,
 *  indexing); questions about them are ordinary agent executions that name the document IDs. Code files are read in the browser and included in the message text, so they pass the same privacy check as any
 *  typed text. Nothing is sent to a provider by this file. */
import type { DocumentInfo, DocumentPages } from '@/types/documents';

import { accessToken, request } from './api';
import { ApiError } from './api-error';
import { API_URL } from './config';

export const MAX_ATTACHMENTS = 5;
export const MAX_DOCUMENT_BYTES = 10 * 1024 * 1024; // the backend's default DOCUMENT_MAX_UPLOAD_BYTES; the server decides
export const MAX_CODE_CHARS = 6000; // a message is limited to 8000 characters in total
export const IMAGE_EXTENSIONS = ['png', 'jpg', 'jpeg', 'webp'] as const;
export const DOCUMENT_EXTENSIONS = ['pdf', 'docx', 'txt', ...IMAGE_EXTENSIONS] as const;
export const MAX_DOCUMENTS_PER_QUESTION = 10; // the server's limit
export const IMAGE_ACCEPT = IMAGE_EXTENSIONS.map((e) => `.${e}`).join(',');
export const CODE_EXTENSIONS = ['py', 'js', 'jsx', 'ts', 'tsx', 'java', 'kt', 'go', 'rs', 'c', 'h', 'cpp', 'hpp', 'cs', 'rb', 'php', 'swift', 'sh', 'sql', 'json', 'yaml', 'yml', 'toml', 'md', 'html', 'css', 'xml', 'csv'] as const;
export const DOCUMENT_ACCEPT = DOCUMENT_EXTENSIONS.map((e) => `.${e}`).join(',');
export const CODE_ACCEPT = CODE_EXTENSIONS.map((e) => `.${e}`).join(',');

export type AttachmentKind = 'document' | 'code';

export const extensionOf = (name: string) => (name.includes('.') ? name.split('.').pop()!.toLowerCase() : '');
export const isImage = (name: string) => (IMAGE_EXTENSIONS as readonly string[]).includes(extensionOf(name));

/** What the server's failure codes mean to a person. */
const REASONS: Record<string, string> = {
  document_no_text: 'No readable text was found.',
  document_encrypted: 'Password-protected PDFs are not supported.',
  document_malformed: 'The file is damaged and could not be read.',
  document_too_many_pages: 'The document has too many pages.',
  document_text_too_long: 'The document has too much text.',
  document_too_many_chunks: 'The document is too long to index.',
  document_image_too_large: 'The image has too many pixels.',
  document_extraction_timeout: 'Reading the document took too long.',
  ocr_unavailable: 'This needs OCR, and the server has no OCR engine installed.',
  ocr_failed: 'The text could not be recognised.',
  ocr_timeout: 'Text recognition took too long.',
  processing_cancelled: 'Processing was cancelled.',
};

export const failureReason = (code: string | null | undefined): string =>
  REASONS[code ?? ''] ?? (code?.startsWith('embedding_') ? 'The text was read but could not be indexed.' : 'The document could not be processed.');

/** What the server is doing with an uploaded document right now. */
export function stageLabel(doc: Pick<DocumentInfo, 'stage' | 'progress'> | undefined): string {
  const { done, total } = doc?.progress ?? { done: 0, total: 0 };
  const pages = total ? ` (page ${Math.min(done + 1, total)} of ${total})` : '';
  const stages: Record<string, string> = { uploaded: 'Uploaded', validating: 'Validating', extracting: `Extracting text${pages}`, ocr: `Reading with OCR${pages}`, indexing: 'Indexing' };
  return stages[doc?.stage ?? ''] ?? 'Processing';
}

/** Why a file cannot be attached, or null. Mirrors the server's rules so the user finds out before uploading; the server
 *  still checks everything again. */
export function validateFile(file: { name: string; size: number }, kind: AttachmentKind): string | null {
  const ext = extensionOf(file.name);
  if (file.size === 0) return `${file.name} is empty.`;
  if (kind === 'document') {
    if (!(DOCUMENT_EXTENSIONS as readonly string[]).includes(ext)) return `${file.name}: only PDF, DOCX, TXT, PNG, JPG and WEBP files can be uploaded.`;
    if (file.size > MAX_DOCUMENT_BYTES) return `${file.name} is larger than ${MAX_DOCUMENT_BYTES / (1024 * 1024)} MB.`;
    return null;
  }
  if (!(CODE_EXTENSIONS as readonly string[]).includes(ext)) return `${file.name}: this type of file is not supported as code or text.`;
  if (file.size > MAX_CODE_CHARS * 4) return `${file.name} is too large to include in a message.`;
  return null;
}

/** Reads a code file as text and checks it is plain text of a size that fits in the message. */
export async function readCode(file: File): Promise<string> {
  const text = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ''));
    reader.onerror = () => reject(new Error(`${file.name} could not be read.`));
    reader.readAsText(file);
  });
  if (text.includes('\u0000')) throw new Error(`${file.name} is not a text file.`);
  if (text.length > MAX_CODE_CHARS) throw new Error(`${file.name} has ${text.length.toLocaleString()} characters; up to ${MAX_CODE_CHARS.toLocaleString()} fit in a message.`);
  return text;
}

export const fence = (name: string, text: string) => {
  const ticks = '`'.repeat(Math.max(3, ...(text.match(/`+/g) ?? []).map((m) => m.length + 1)));
  return `File: ${name}\n${ticks}\n${text}\n${ticks}`;
};

/** Development-mode document scope: a random key kept in this browser and sent as X-Document-Scope (the server stores only
 *  its hash). With sign-in the server uses the verified user instead and ignores it. */
const SCOPE_KEY = 'agentvision.web.documentScope.v1';
export function documentScope(): string {
  try {
    const stored = localStorage.getItem(SCOPE_KEY);
    if (stored && /^[A-Za-z0-9_-]{32,128}$/.test(stored)) return stored;
    const key = Array.from(crypto.getRandomValues(new Uint8Array(32)), (b) => b.toString(16).padStart(2, '0')).join('');
    localStorage.setItem(SCOPE_KEY, key);
    return key;
  } catch {
    return 'session-only-scope-'.padEnd(40, 'x') + Math.random().toString(36).slice(2);
  }
}

/** The scope key is only for servers without sign-in; with sign-in the server's CORS rules do not accept the header. */
export const scopeHeaders = async (): Promise<Record<string, string>> => ((await accessToken()) ? {} : { 'X-Document-Scope': documentScope() });

export interface Upload {
  promise: Promise<DocumentInfo>;
  cancel: () => void;
}

/** Uploads with progress (fetch cannot report it). The server answers at once and reads the file in the background. */
export function uploadDocument(file: File, onProgress: (fraction: number) => void): Upload {
  const xhr = new XMLHttpRequest();
  const promise = (async () => {
    const token = await accessToken();
    return new Promise<DocumentInfo>((resolve, reject) => {
      xhr.open('POST', `${API_URL}/api/documents?background=true`);
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
      else xhr.setRequestHeader('X-Document-Scope', documentScope());
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
      xhr.onerror = () => reject(new ApiError(`Cannot reach the backend at ${API_URL}.`, 'network_error'));
      xhr.onabort = () => reject(new ApiError('The upload was cancelled.', 'cancelled'));
      xhr.ontimeout = () => reject(new ApiError('The upload took too long.', 'timeout'));
      xhr.onload = () => {
        let body: { error?: { message?: string; code?: string } } & Partial<DocumentInfo> = {};
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          // handled below
        }
        if (xhr.status >= 200 && xhr.status < 300 && body.id) resolve(body as DocumentInfo);
        else reject(new ApiError(body.error?.message ?? `The upload failed (HTTP ${xhr.status}).`, body.error?.code ?? 'http_error', xhr.status));
      };
      xhr.timeout = 180_000;
      const form = new FormData();
      form.append('file', file);
      xhr.send(form);
    });
  })();
  return { promise, cancel: () => xhr.abort() };
}

const enc = encodeURIComponent;
const call = async <T>(path: string, init: RequestInit = {}, timeoutMs = 20_000) => request<T>(path, { ...init, headers: await scopeHeaders() }, true, timeoutMs);

export const documents = {
  list: () => call<{ documents: DocumentInfo[] }>('/api/documents').then((r) => r.documents),
  get: (id: string) => call<DocumentInfo>(`/api/documents/${enc(id)}`),
  pages: (id: string, offset = 0, limit = 20) => call<DocumentPages>(`/api/documents/${enc(id)}/pages?offset=${offset}&limit=${limit}`),
  decide: (id: string, decision: 'confirm' | 'redact') => call<DocumentInfo>(`/api/documents/${enc(id)}/privacy-decision`, { method: 'POST', body: JSON.stringify({ decision }) }, 180_000),
  /** Deletes the document, its text and its index; stops processing if it is still running. */
  remove: async (id: string) => {
    const token = await accessToken();
    const response = await fetch(`${API_URL}/api/documents/${enc(id)}`, {
      method: 'DELETE',
      headers: token ? { Authorization: `Bearer ${token}` } : { 'X-Document-Scope': documentScope() },
    }).catch(() => null);
    if (!response?.ok && response?.status !== 404) throw new ApiError('The document could not be deleted.', 'delete_failed', response?.status);
  },
};
