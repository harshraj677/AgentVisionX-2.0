'use client';
/** The pieces of one assistant turn: the execution panel (live or saved) and the reply. */
import { Check, Copy, Network, RefreshCw } from 'lucide-react';
import { useState } from 'react';

import type { ChatMessage } from '~/lib/chat';

import { Markdown, Sources } from './markdown';
import { Button } from './ui';

export function Reply({ message, focused, onShowWorkflow, onRegenerate }: { message: ChatMessage; focused?: boolean; onShowWorkflow?: (executionId: string) => void; onRegenerate?: () => void }) {
  const [copied, setCopied] = useState(false);
  const sources = message.run?.sources ?? [];
  const privacy = message.run?.responsePrivacy;
  const passages = message.passages ?? [];
  const copy = () =>
    navigator.clipboard.writeText(message.content).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  return (
    <article className="space-y-2">
      <div className="max-w-[min(90%,180ch)]">
        <Markdown>{message.content}</Markdown>
      </div>
      {privacy && privacy.status !== 'clean' ? (
        <p role="alert" className="text-warn">
          Privacy check on this reply: {privacy.status} ({Object.keys(privacy.categories).join(', ')}).
        </p>
      ) : null}
      {passages.length ? (
        <details>
          <summary className="cursor-pointer text-muted">
            {passages.filter((p) => p.cited).length || passages.length} passage(s) from your documents{message.evidence === 'insufficient_evidence' ? ' · not enough evidence' : ''}
          </summary>
          <ul className="mt-2 space-y-1 text-sm">
            {passages.map((p) => (
              <li key={p.chunk_id}>
                <span className="text-muted">[{p.ref}]</span> {p.filename}
                {p.page_number ? `, page ${p.page_number}` : ''}
                {p.cited ? '' : ' · not cited'}
                {p.excerpt ? <span className="block text-muted">{p.excerpt}</span> : null}
              </li>
            ))}
          </ul>
        </details>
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
    </article>
  );
}
