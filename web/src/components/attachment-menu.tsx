'use client';
/** The "+" menu of the composer. Each row is either connected to something real or shown disabled with the reason. */
import { Code2, FileText, FolderOpen, Globe, Image as ImageIcon, Microscope, Network, Wand2 } from 'lucide-react';
import Link from 'next/link';
import { useEffect, useRef, type ReactNode } from 'react';

export type ToolMode = 'auto' | 'search' | 'research';

interface Props {
  mode: ToolMode;
  onMode: (mode: ToolMode) => void;
  onPickDocuments: () => void;
  onPickImages: () => void;
  onShowDocuments: () => void;
  onPickCode: () => void;
  onClose: () => void;
}

function Item({ icon, title, description, onClick, disabled, active, href }: { icon: ReactNode; title: string; description: string; onClick?: () => void; disabled?: boolean; active?: boolean; href?: string }) {
  const body = (
    <>
      <span aria-hidden className="mt-0.5 text-muted">
        {icon}
      </span>
      <span className="min-w-0">
        <span className="block font-medium">{title}</span>
        <span className="block text-xs text-muted">{description}</span>
      </span>
    </>
  );
  const cls = `flex w-full items-start gap-3 rounded-lg px-3 py-2 text-left ${disabled ? 'cursor-not-allowed opacity-50' : 'hover:bg-subtle'} ${active ? 'bg-accent-soft' : ''}`;
  if (href && !disabled) {
    return (
      <Link role="menuitem" href={href} className={cls} onClick={onClick}>
        {body}
      </Link>
    );
  }
  return (
    <button type="button" role="menuitem" disabled={disabled} aria-disabled={disabled} aria-checked={active} className={cls} onClick={onClick}>
      {body}
    </button>
  );
}

const Heading = ({ children }: { children: string }) => <p className="px-3 pb-1 pt-2 text-xs font-medium uppercase tracking-wide text-muted">{children}</p>;

export function AttachmentMenu({ mode, onMode, onPickDocuments, onPickImages, onShowDocuments, onPickCode, onClose }: Props) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const away = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node) && !(e.target as Element).closest?.('[data-menu-trigger]')) onClose();
    };
    const escape = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    document.addEventListener('mousedown', away);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('mousedown', away);
      document.removeEventListener('keydown', escape);
    };
  }, [onClose]);
  const pick = (fn: () => void) => () => {
    fn();
    onClose();
  };
  return (
    <div ref={box} role="menu" aria-label="Attachments and tools" className="absolute bottom-full left-0 z-30 mb-2 max-h-[60vh] w-80 max-w-[calc(100vw-2rem)] overflow-y-auto rounded-xl border border-line bg-panel p-1.5 shadow-lg">
      <Heading>Files</Heading>
      <Item icon={<FileText className="size-4" />} title="Upload documents" description="PDF, DOCX or TXT, including scanned PDFs. Ask questions with page references." onClick={pick(onPickDocuments)} />
      <Item icon={<Code2 className="size-4" />} title="Add code files" description="Include source or text files in your message for explanation or review (code analysis)." onClick={pick(onPickCode)} />
      <Item icon={<ImageIcon className="size-4" />} title="Add photos and images" description="PNG, JPG or WEBP. The text in them is read with OCR; the picture itself is not interpreted." onClick={pick(onPickImages)} />
      <Item icon={<FolderOpen className="size-4" />} title="Your documents" description="Attach, preview or delete documents you uploaded before." onClick={pick(onShowDocuments)} />
      <Heading>Research and tools</Heading>
      <Item icon={<Globe className="size-4" />} title="Web search" description="Search the web (Tavily) and answer with sources." active={mode === 'search'} onClick={pick(() => onMode(mode === 'search' ? 'auto' : 'search'))} />
      <Item icon={<Microscope className="size-4" />} title="Deep research" description="Run the Research Agent over web results." active={mode === 'research'} onClick={pick(() => onMode(mode === 'research' ? 'auto' : 'research'))} />
      <Item icon={<Network className="size-4" />} title="Agent workflow" description="Let the router choose the agents (default)." active={mode === 'auto'} onClick={pick(() => onMode('auto'))} />
      <Item icon={<Wand2 className="size-4" />} title="Prompt tools" description="Open the Prompt Playground." href="/playground" onClick={onClose} />
    </div>
  );
}
