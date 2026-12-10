'use client';
/** Model output as Markdown. Raw HTML is not rendered, images are dropped (a remote image would leak the reader's
 *  address), and links open separately without access to this page. */
import { Check, Copy } from 'lucide-react';
import { isValidElement, useRef, useState, type ComponentProps } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

import type { AgentSource } from '@/types/agents';

/** A fenced code block with its language and a copy button. */
function CodeBlock({ children, ...props }: ComponentProps<'pre'>) {
  const pre = useRef<HTMLPreElement>(null);
  const [copied, setCopied] = useState(false);
  const language = isValidElement<{ className?: string }>(children) ? /language-([\w+-]+)/.exec(children.props.className ?? '')?.[1] : undefined;
  const copy = () =>
    void navigator.clipboard?.writeText(pre.current?.textContent ?? '').then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  return (
    <div className="code-block">
      <div className="flex items-center justify-between border-b border-line px-3 py-1 text-xs text-muted">
        <span>{language ?? 'code'}</span>
        <button type="button" aria-label="Copy code" onClick={copy} className="inline-flex items-center gap-1 hover:text-ink">
          {copied ? <Check className="size-3" /> : <Copy className="size-3" />}
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre ref={pre} {...props}>
        {children}
      </pre>
    </div>
  );
}

export function Markdown({ children }: { children: string }) {
  return (
    <div className="prose-chat break-words">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        disallowedElements={['img']}
        components={{
          a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" />,
          pre: ({ node: _node, ...props }) => <CodeBlock {...props} />,
        }}>
        {children}
      </ReactMarkdown>
    </div>
  );
}

export function Sources({ sources }: { sources: AgentSource[] }) {
  return (
    <ol className="space-y-1.5">
      {sources.map((s) => (
        <li key={s.id} className="flex gap-2">
          <span className="text-muted tabular-nums">[{s.id}]</span>
          <span className="min-w-0">
            {/^https?:\/\//i.test(s.url) ? (
              <a className="text-accent underline break-words" href={s.url} target="_blank" rel="noopener noreferrer">
                {s.title}
              </a>
            ) : (
              <span>{s.title}</span>
            )}
            <span className="text-muted">
              {' '}
              · {s.domain}
              {s.cited === false ? ' · not cited' : ''}
              {s.flags.includes('possible_prompt_injection') ? ' · instruction-like text removed' : ''}
            </span>
          </span>
        </li>
      ))}
    </ol>
  );
}
