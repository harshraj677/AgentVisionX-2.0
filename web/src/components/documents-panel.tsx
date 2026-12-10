'use client';
/** Panels above the composer: the documents stored for this user, and the text the server read from one of them. */
import { X } from 'lucide-react';
import { useCallback, useEffect, useState, type ReactNode } from 'react';

import type { DocumentInfo, DocumentPageResult } from '@/types/documents';

import { documents, extensionOf, failureReason } from '~/lib/documents';

import { Button } from './ui';

const PAGE_BATCH = 10;
const message = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong.');

/** How a piece of text was read from the file. */
export function methodLabel(method: string | undefined, filename: string): string {
  if (method === 'ocr') return 'OCR';
  if (method === 'failed') return 'Could not be read';
  if (method === 'none') return 'No text';
  return extensionOf(filename) === 'pdf' ? 'Native PDF text' : 'File text';
}

function Shell({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <section aria-label={title} className="mb-2 flex max-h-[45vh] flex-col rounded-xl border border-line bg-panel shadow-sm">
      <header className="flex items-center justify-between gap-3 border-b border-line px-3 py-2">
        <h2 className="min-w-0 truncate text-sm font-semibold">{title}</h2>
        <button type="button" aria-label={`Close ${title}`} onClick={onClose}>
          <X className="size-4" />
        </button>
      </header>
      <div className="min-h-0 overflow-y-auto px-3 py-2 text-sm">{children}</div>
    </section>
  );
}

export function DocumentText({ doc, onClose }: { doc: { id: string; filename: string }; onClose: () => void }) {
  const [pages, setPages] = useState<DocumentPageResult[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(
    (offset: number) =>
      documents.pages(doc.id, offset, PAGE_BATCH).then(
        (r) => {
          setPages((p) => [...p.slice(0, offset), ...r.pages]);
          setTotal(r.total);
        },
        (e) => setError(message(e)),
      ),
    [doc.id],
  );
  useEffect(() => void load(0), [load]);
  return (
    <Shell title={`Text read from ${doc.filename}`} onClose={onClose}>
      {error ? (
        <p role="alert" className="text-bad">
          {error}
        </p>
      ) : total === null ? (
        <p className="text-muted">Loading…</p>
      ) : (
        <>
          {pages.map((p, i) => (
            <div key={i} className="mb-3">
              <p className="text-xs font-medium text-muted">
                {p.page_number ? `Page ${p.page_number} · ` : ''}
                {methodLabel(p.method, doc.filename)}
                {p.method === 'ocr' && p.confidence != null ? ` · ${Math.round(p.confidence)}% word confidence` : ''}
              </p>
              <p className="whitespace-pre-wrap break-words">{p.text || (p.error_code ? failureReason(p.error_code) : '')}</p>
            </div>
          ))}
          {pages.length < total ? <Button onClick={() => void load(pages.length)}>Show more pages</Button> : null}
        </>
      )}
    </Shell>
  );
}

interface LibraryProps {
  onAttach: (doc: DocumentInfo) => void;
  onView: (doc: DocumentInfo) => void;
  onDeleted: (id: string) => void;
  onClose: () => void;
}

export function DocumentLibrary({ onAttach, onView, onDeleted, onClose }: LibraryProps) {
  const [docs, setDocs] = useState<DocumentInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  useEffect(() => void documents.list().then(setDocs, (e) => setError(message(e))), []);

  async function remove(id: string) {
    setError(null);
    try {
      await documents.remove(id);
      setDocs((all) => all?.filter((d) => d.id !== id) ?? null);
      onDeleted(id);
    } catch (e) {
      setError(message(e));
    }
  }

  return (
    <Shell title="Your documents" onClose={onClose}>
      {error ? (
        <p role="alert" className="text-bad">
          {error}
        </p>
      ) : null}
      {docs === null ? (
        error ? null : <p className="text-muted">Loading…</p>
      ) : !docs.length ? (
        <p className="text-muted">No documents are stored.</p>
      ) : (
        <ul className="divide-y divide-line">
          {docs.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
              <span className="min-w-0 flex-1 truncate font-medium" title={d.filename}>
                {d.filename}
              </span>
              <span className="text-xs text-muted">
                {d.page_count ? `${d.page_count} page${d.page_count === 1 ? '' : 's'} · ` : ''}
                {d.status === 'ready' || d.usable ? 'Ready' : d.status === 'processing' ? 'Processing' : d.status === 'needs_review' ? 'Needs privacy review' : failureReason(d.error_code)}
              </span>
              {d.status !== 'failed' || d.usable ? (
                <button type="button" className="font-medium text-accent" onClick={() => onAttach(d)}>
                  Attach
                </button>
              ) : null}
              {d.status !== 'processing' ? (
                <button type="button" className="text-accent" onClick={() => onView(d)}>
                  View text
                </button>
              ) : null}
              {confirming === d.id ? (
                <button type="button" className="font-medium text-bad" onClick={() => void remove(d.id)}>
                  Confirm delete
                </button>
              ) : (
                <button type="button" aria-label={`Delete ${d.filename}`} className="text-bad" onClick={() => setConfirming(d.id)}>
                  Delete
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Shell>
  );
}
