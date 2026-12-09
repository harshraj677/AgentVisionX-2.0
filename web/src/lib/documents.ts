/** Chat attachments. Documents (PDF, TXT) go through the existing documents API (upload, privacy review, indexing, ask).
 *  Code files are read in the browser and included in the message text, so they pass the same privacy check as any
 *  typed text. Nothing is sent to a provider by this file. */
import type { AskDocumentsRequest, AskDocumentsResponse, DocumentInfo } from '@/types/documents';

import { accessToken, request } from './api';
import { ApiError } from './api-error';
import { API_URL } from './config';

export const MAX_ATTACHMENTS = 5;
export const MAX_DOCUMENT_BYTES = 10 * 1024 * 1024; // the backend's default DOCUMENT_MAX_UPLOAD_BYTES; the server decides
export const MAX_CODE_CHARS = 6000; // a message is limited to 8000 characters in total
export const DOCUMENT_EXTENSIONS = ['pdf', 'txt'] as const;
export const CODE_EXTENSIONS = ['py', 'js', 'jsx', 'ts', 'tsx', 'java', 'kt', 'go', 'rs', 'c', 'h', 'cpp', 'hpp', 'cs', 'rb', 'php', 'swift', 'sh', 'sql', 'json', 'yaml', 'yml', 'toml', 'md', 'html', 'css', 'xml', 'csv'] as const;
export const DOCUMENT_ACCEPT = DOCUMENT_EXTENSIONS.map((e) => `.${e}`).join(',');
export const CODE_ACCEPT = CODE_EXTENSIONS.map((e) => `.${e}`).join(',');

export type AttachmentKind = 'document' | 'code';

export const extensionOf = (name: string) => (name.includes('.') ? name.split('.').pop()!.toLowerCase() : '');

/** Why a file cannot be attached, or null. Mirrors the server's rules so the user finds out before uploading; the server
 *  still checks everything again. */
export function validateFile(file: { name: string; size: number }, kind: AttachmentKind): string | null {
  const ext = extensionOf(file.name);
  if (file.size === 0) return `${file.name} is empty.`;
  if (kind === 'document') {
    if (!(DOCUMENT_EXTENSIONS as readonly string[]).includes(ext)) return `${file.name}: only PDF and TXT documents can be uploaded.`;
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

const scoped = (init: RequestInit = {}): RequestInit => ({ ...init, headers: { ...(init.headers as Record<string, string> | undefined), 'X-Document-Scope': documentScope() } });

export interface Upload {
  promise: Promise<DocumentInfo>;
  cancel: () => void;
}

/** Uploads with progress (fetch cannot report it). Indexing happens on the server before it answers. */
export function uploadDocument(file: File, onProgress: (fraction: number) => void): Upload {
  const xhr = new XMLHttpRequest();
  const promise = (async () => {
    const token = await accessToken();
    return new Promise<DocumentInfo>((resolve, reject) => {
      xhr.open('POST', `${API_URL}/api/documents`);
      xhr.setRequestHeader('X-Document-Scope', documentScope());
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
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
const post = (body: unknown): RequestInit => scoped({ method: 'POST', body: JSON.stringify(body) });

export const documents = {
  decide: (id: string, decision: 'confirm' | 'redact') => request<DocumentInfo>(`/api/documents/${enc(id)}/privacy-decision`, post({ decision }), true, 180_000),
  remove: async (id: string) => {
    await fetch(`${API_URL}/api/documents/${enc(id)}`, {
      method: 'DELETE',
      headers: { 'X-Document-Scope': documentScope(), ...((await accessToken()) ? { Authorization: `Bearer ${await accessToken()}` } : {}) },
    }).catch(() => {});
  },
  ask: (body: AskDocumentsRequest) => request<AskDocumentsResponse>('/api/documents/ask', post(body), true, 120_000),
};
