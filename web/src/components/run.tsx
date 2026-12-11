'use client';
/** The pieces of one assistant turn: the execution panel (live or saved) and the reply. */
import { Activity, Check, Copy, Network, RefreshCw } from 'lucide-react';
import { useState } from 'react';

import type { ChatMessage } from '~/lib/chat';

import { methodLabel } from './documents-panel';
import { Markdown, Sources } from './markdown';
import { Button } from './ui';

export function Reply({ message, focused, onShowWorkflow, onRegenerate }: { message: ChatMessage; focused?: boolean; onShowWorkflow?: (executionId: string) => void; onRegenerate?: () => void }) {
  const [copied, setCopied] = useState(false);
  const sources = message.run?.sources ?? [];
  const privacy = message.run?.responsePrivacy;
  const passages = message.passages ?? [];
  const flaggedPages = [...new Set(passages.filter((p) => p.flags?.includes('possible_prompt_injection')).map((p) => (p.page_number ? `${p.filename} (page ${p.page_number})` : p.filename)))];
  const copy = () =>
    navigator.clipboard.writeText(message.content).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  return (
    <article className="flex gap-3">
      <span aria-hidden className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent">
        <Activity className="size-4" />
      </span>
      <div className="min-w-0 flex-1 space-y-2">
      <div className="max-w-[110ch]">
        <Markdown>{message.content}</Markdown>
      </div>
      {privacy && privacy.status !== 'clean' ? (
        <p role="alert" className="text-warn">
          Privacy check on this reply: {privacy.status} ({Object.keys(privacy.categories).join(', ')}).
        </p>
      ) : null}
      {flaggedPages.length ? (
        <p role="alert" className="text-warn">
          Some text in {flaggedPages.join(', ')} read like instructions to the AI. Those sentences were not given to it; check the document if you did not expect this.
        </p>
      ) : null}
      {passages.length ? (
        <details>
          <summary className="cursor-pointer text-muted">
            Document references: {passages.filter((p) => p.cited).length} cited of {passages.length} passage(s)
            {message.evidence === 'insufficient_evidence' ? ' · not enough evidence' : message.evidence === 'uncited' ? ' · the reply cites no passage' : ''}
          </summary>
          {message.partial ? <p className="mt-2 text-sm text-muted">Only part of the documents was read for this reply.</p> : null}
          <ul className="mt-2 space-y-2 text-sm">
            {passages.map((p) => (
              <li key={p.ref}>
                <span className="text-muted">[{p.ref}]</span> {p.filename}
                {p.page_number ? `, page ${p.page_number}` : ''}
                <span className="text-muted">
                  {p.extraction_method ? ` · ${methodLabel(p.extraction_method, p.filename)}` : ''}
                  {p.cited ? '' : ' · not cited'}
                </span>
                {p.excerpt ? <span className="block text-muted">{p.excerpt}</span> : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {message.fallbacks?.length ? (
        <p className="text-sm text-warn">
          A backup model was used: {[...new Set(message.fallbacks.map((f) => `${f.provider}/${f.model}${f.reason ? ` (${f.reason.replace(/_/g, ' ')})` : ''}`))].join(', ')}.
        </p>
      ) : null}
      {sources.length ? (
        <details>
          <summary className="cursor-pointer text-muted">{sources.length} sources</summary>
          <div className="mt-2">
            <Sources sources={sources} />
          </div>
        </details>
      ) : null}
      <div className="-ml-3 flex flex-wrap items-center">
      <Button variant="ghost" onClick={() => void copy()}>
        {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
        {copied ? 'Copied' : 'Copy'}
      </Button>
      {onShowWorkflow && message.executionId && !focused ? (
        <Button variant="ghost" onClick={() => onShowWorkflow(message.executionId!)}>
          <Network className="size-3.5" /> Show workflow
        </Button>
      ) : null}
      {onRegenerate ? (
        <Button variant="ghost" onClick={onRegenerate}>
          <RefreshCw className="size-3.5" /> Regenerate
        </Button>
      ) : null}
      </div>
      </div>
    </article>
  );
}
