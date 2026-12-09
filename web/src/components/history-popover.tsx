'use client';
/** Searchable list of previous conversations (kept in this browser). Opens below the button; Escape or a click outside closes it. */
import { ChevronDown, Search, Trash2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';

import type { Conversation } from '~/lib/chat';

import { Button } from './ui';

export function HistoryPopover({ conversations, activeId, onOpen, onDelete }: { conversations: Conversation[]; activeId: string | null; onOpen: (id: string) => void; onDelete: (c: Conversation) => void }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const escape = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', away);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('mousedown', away);
      document.removeEventListener('keydown', escape);
    };
  }, [open]);
  const needle = query.trim().toLowerCase();
  const shown = conversations.filter((c) => !needle || c.title.toLowerCase().includes(needle) || c.messages.some((m) => m.content.toLowerCase().includes(needle)));
  return (
    <div ref={box} className="relative">
      <Button variant="secondary" aria-expanded={open} aria-label="Conversation history" onClick={() => setOpen((v) => !v)}>
        History <ChevronDown className="size-3.5" />
      </Button>
      {open ? (
        <div role="region" aria-label="Conversations" className="absolute right-0 top-full z-40 mt-1 w-80 max-w-[calc(100vw-2rem)] rounded-xl border border-line bg-panel p-2 shadow-lg">
          <label className="mb-1 flex items-center gap-2 rounded-md border border-line px-2 py-1">
            <Search aria-hidden className="size-3.5 text-muted" />
            <input autoFocus type="search" aria-label="Search conversations" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search conversations" className="min-w-0 flex-1 bg-transparent outline-none" />
          </label>
          {shown.length ? (
            <ul className="max-h-72 overflow-y-auto">
              {shown.map((c) => (
                <li key={c.id} className={`group flex items-center rounded-md ${c.id === activeId ? 'bg-accent-soft text-accent' : 'hover:bg-subtle'}`}>
                  <button type="button" className="min-w-0 flex-1 truncate px-2 py-1.5 text-left" onClick={() => (onOpen(c.id), setOpen(false), setQuery(''))}>
                    {c.title}
                  </button>
                  <button type="button" aria-label={`Delete conversation ${c.title}`} className="px-2 text-muted opacity-0 focus:opacity-100 group-hover:opacity-100" onClick={() => onDelete(c)}>
                    <Trash2 className="size-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="px-2 py-2 text-muted">{conversations.length ? 'No conversation matches.' : 'No conversations yet.'}</p>
          )}
          <p className="border-t border-line px-2 pt-1 text-xs text-muted">History is kept in this browser only.</p>
        </div>
      ) : null}
    </div>
  );
}
