'use client';
/** Model output as Markdown. Raw HTML is not rendered, images are dropped (a remote image would leak the reader's
 *  address), and links open separately without access to this page. */
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

import type { AgentSource } from '@/types/agents';

export function Markdown({ children }: { children: string }) {
  return (
    <div className="prose-chat break-words">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        disallowedElements={['img']}
        components={{
          a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noopener noreferrer" />,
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
