import type {
  ChatResponse,
  ReadyResponse,
  HealthResponse,
  OptimizeResult,
  PrivacyRedactResult,
  PrivacyScan,
  PromptSource,
  RouterModels,
  Role,
  RoutingPreference,
} from '@/types/chat';
import type { AskDocumentsRequest, AskDocumentsResponse, DocumentInfo } from '@/types/documents';
import type { ResearchRequest, ResearchResponse } from '@/types/research';

import { getApiUrl } from './config';
import { getDocumentScope } from './documentScope';
import { INVALID_RESPONSE_MESSAGE, UPLOAD_NOT_COMPLETED_MESSAGE, expectObject, networkErrorMessage, timeoutMessage, validateChat, validateDocumentList, validateHealth, validateReady } from './validate';

export class ApiError extends Error {
  constructor(
    message: string,
    public code: string,
    public status?: number,
    public requestId?: string,
    public details?: unknown,
  ) {
    super(message);
  }
}

/** Development-only diagnostics (Metro console). Never receives bodies, file names, file paths, headers or tokens. */
function devLog(message: string): void {
  if (typeof __DEV__ !== 'undefined' && __DEV__) console.log(`[api] ${message}`);
}

/** What a failed fetch threw, reduced to "Name: message" with URLs and file paths removed. React Native reports an
 *  unreadable upload file and a dropped connection with the same TypeError, so this cannot tell them apart by itself. */
function describeThrown(e: unknown): string {
  const raw = e instanceof Error ? `${e.name}: ${e.message}` : typeof e;
  return raw.replace(/[a-z][a-z0-9+.-]*:\/\/\S+/gi, '<url>').slice(0, 160);
}

async function request<T>(
  path: string,
  init: RequestInit,
  timeoutMs: number,
  external?: AbortSignal,
  validate: (body: unknown) => void = expectObject,
): Promise<T> {
  // Stopped before the request even started (e.g. while the document scope was loading): do not send it at all.
  if (external?.aborted) throw new ApiError('Stopped waiting for the server.', 'cancelled');
  const url = `${getApiUrl()}${path}`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const onExternalAbort = () => controller.abort();
  external?.addEventListener('abort', onExternalAbort);
  let response: Response;
  const startedAt = Date.now();
  try {
    response = await fetch(url, { ...init, signal: controller.signal });
  } catch (e) {
    const cause = describeThrown(e);
    devLog(`${init.method ?? 'GET'} ${path} did not complete after ${Date.now() - startedAt} ms: ${cause}${external?.aborted ? ' (stopped by user)' : controller.signal.aborted ? ' (timeout)' : ''}`);
    if (external?.aborted) {
      // Only the app stops waiting. The server may still finish (and be billed for) work already started.
      throw new ApiError('Stopped waiting for the server.', 'cancelled');
    }
    if (controller.signal.aborted) {
      throw new ApiError(timeoutMessage(getApiUrl()), 'timeout', undefined, undefined, { cause });
    }
    throw new ApiError(networkErrorMessage(getApiUrl()), 'network_error', undefined, undefined, { cause });
  } finally {
    clearTimeout(timer);
    external?.removeEventListener('abort', onExternalAbort);
  }

  let body: any = null;
  try {
    body = await response.json();
  } catch {
    // Non-JSON body; handled below.
  }
  if (!response.ok) {
    const err = body?.error;
    throw new ApiError(
      err?.message ?? `Server returned an error (HTTP ${response.status}).`,
      err?.code ?? 'http_error',
      response.status,
      err?.request_id,
      err?.details,
    );
  }
  if (response.status === 204) return null as T;
  try {
    validate(body); // a 200 that is not our JSON (captive portal, proxy, wrong server) must not reach the UI
  } catch {
    throw new ApiError(INVALID_RESPONSE_MESSAGE, 'invalid_response', response.status);
  }
  return body as T;
}

export function checkHealth(): Promise<HealthResponse> {
  return request<HealthResponse>('/health', { method: 'GET' }, 6000, undefined, validateHealth);
}

/** Readiness: can the backend reach its documents database? One cheap call, made only when the user checks. */
export function checkReady(): Promise<ReadyResponse> {
  return request<ReadyResponse>('/api/ready', { method: 'GET' }, 8000, undefined, validateReady);
}

export function sendChat(
  messages: { role: Role; content: string }[],
  promptSource?: PromptSource,
  routing?: RoutingPreference,
): Promise<ChatResponse> {
  return request<ChatResponse>(
    '/api/chat',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      // privacy_ack: the user has already been through the privacy review for this conversation.
      body: JSON.stringify({
        messages,
        privacy_ack: true,
        prompt_source: promptSource,
        // Omitted = the server's default policy. The server picks the provider; keys never leave it.
        routing_policy: routing?.policy,
        model: routing?.policy === 'manual' ? routing.model : undefined,
      }),
    },
    100000, // the server may try one fallback model (see ROUTER_TOTAL_TIMEOUT_SECONDS)
    undefined,
    validateChat,
  );
}

const jsonPost = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

/** Local check on the backend. The text is not sent to any AI provider. */
export function scanPrompt(text: string): Promise<PrivacyScan> {
  return request<PrivacyScan>('/api/privacy/scan', jsonPost({ text }), 20000);
}

export function redactPrompt(text: string): Promise<PrivacyRedactResult> {
  return request<PrivacyRedactResult>('/api/privacy/redact', jsonPost({ text }), 20000);
}

/** Local, deterministic suggestion. Calls no AI provider; nothing is sent until the user approves a version. */
export function optimizePrompt(text: string): Promise<OptimizeResult> {
  return request<OptimizeResult>('/api/optimize', jsonPost({ text }), 20000);
}

export function getRouterModels(): Promise<RouterModels> {
  return request<RouterModels>('/api/router/models', { method: 'GET' }, 8000);
}

/** One web search + one grounded answer. Only `question` is sent to the search service (after privacy checks). */
export function runResearch(body: ResearchRequest, signal?: AbortSignal): Promise<ResearchResponse> {
  return request<ResearchResponse>('/api/research', jsonPost(body), 120000, signal);
}

// ---- documents: every call carries this device's document scope (see services/documentScope.ts) ----

async function scoped(init: RequestInit = {}): Promise<RequestInit> {
  return { ...init, headers: { ...(init.headers as Record<string, string> | undefined), 'X-Document-Scope': await getDocumentScope() } };
}

export async function listDocuments(): Promise<DocumentInfo[]> {
  const res = await request<{ documents: DocumentInfo[] }>('/api/documents', await scoped({ method: 'GET' }), 15000, undefined, validateDocumentList);
  return res.documents;
}

/** Uploads one PDF/TXT. The server extracts text and privacy-scans it before anything is sent for indexing. */
export async function uploadDocument(
  file: { uri: string; name: string; mimeType?: string | null; size?: number | null },
  signal?: AbortSignal,
): Promise<DocumentInfo> {
  if (!file.uri) throw new ApiError('No file was selected.', 'file_unreadable');
  if (file.size === 0) throw new ApiError('The selected file is empty.', 'file_empty'); // nothing to send; the server would reject it anyway
  // Metadata only: never the name, the path or the contents.
  devLog(`upload start scheme=${file.uri.split(':')[0]} ext=${/\.([a-z0-9]{1,5})$/i.exec(file.name)?.[1]?.toLowerCase() ?? 'none'} mime=${file.mimeType ?? 'none'} size=${file.size ?? 'unknown'}`);
  const form = new FormData();
  // React Native's FormData accepts a { uri, name, type } descriptor for files.
  form.append('file', { uri: file.uri, name: file.name, type: file.mimeType || 'application/octet-stream' } as unknown as Blob);
  try {
    return await request<DocumentInfo>('/api/documents', await scoped({ method: 'POST', body: form }), 180000, signal);
  } catch (e) {
    if (e instanceof ApiError && e.code === 'network_error' && !signal?.aborted) {
      // The request failed before any reply. If the backend answers a health check right now, the URL and Wi-Fi are fine
      // and the failure is specific to this upload (unreadable file, oversized body, dropped transfer): say so instead of
      // sending the user to check the Backend URL.
      const reachable = await checkHealth().then(() => true, () => false);
      devLog(`upload failed; backend reachable afterwards: ${reachable}`);
      if (reachable) throw new ApiError(UPLOAD_NOT_COMPLETED_MESSAGE, 'upload_failed', undefined, undefined, e.details);
    }
    throw e;
  }
}

export async function decideDocumentPrivacy(id: string, decision: 'confirm' | 'redact'): Promise<DocumentInfo> {
  return request<DocumentInfo>(`/api/documents/${encodeURIComponent(id)}/privacy-decision`, await scoped(jsonPost({ decision })), 180000);
}

export async function reindexDocument(id: string): Promise<DocumentInfo> {
  return request<DocumentInfo>(`/api/documents/${encodeURIComponent(id)}/reindex`, await scoped({ method: 'POST' }), 180000);
}

export async function deleteDocument(id: string): Promise<void> {
  await request<null>(`/api/documents/${encodeURIComponent(id)}`, await scoped({ method: 'DELETE' }), 15000);
}

export async function askDocuments(body: AskDocumentsRequest, signal?: AbortSignal): Promise<AskDocumentsResponse> {
  return request<AskDocumentsResponse>('/api/documents/ask', await scoped(jsonPost(body)), 120000, signal);
}
