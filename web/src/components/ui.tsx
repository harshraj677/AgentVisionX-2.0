'use client';
/** Small shared building blocks, in the shadcn style: plain elements with Tailwind classes. */
import type { ButtonHTMLAttributes, ReactNode } from 'react';

import { titleCase } from '~/lib/format';

export function Button({
  variant = 'secondary',
  className = '',
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost' | 'danger' }) {
  const look = {
    primary: 'bg-accent text-white dark:text-black hover:opacity-90',
    secondary: 'border border-line bg-panel hover:bg-subtle',
    ghost: 'hover:bg-subtle text-muted hover:text-ink',
    danger: 'border border-line text-bad hover:bg-subtle',
  }[variant];
  return (
    <button
      type="button"
      className={`inline-flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${look} ${className}`}
      {...props}
    />
  );
}

export function Panel({ title, action, children, className = '' }: { title?: string; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`min-w-0 rounded-lg border border-line bg-panel ${className}`}>
      {title ? (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-2.5">
          <h2 className="text-sm font-semibold">{title}</h2>
          {action}
        </header>
      ) : null}
      {children}
    </section>
  );
}

/** One bordered row of figures, rather than a grid of floating cards. */
export function Stats({ items }: { items: { label: string; value: ReactNode; note?: string }[] }) {
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-3 xl:grid-cols-6">
      {items.map((i) => (
        <div key={i.label} className="bg-panel px-4 py-3">
          <dt className="text-xs text-muted">{i.label}</dt>
          <dd className="mt-0.5 text-xl font-semibold tabular-nums">{i.value}</dd>
          {i.note ? <dd className="text-xs text-muted">{i.note}</dd> : null}
        </div>
      ))}
    </dl>
  );
}

const STATUS_COLOR: Record<string, string> = {
  completed: 'bg-ok',
  failed: 'bg-bad',
  running: 'bg-running animate-pulse',
  queued: 'bg-running/50',
  retrying: 'bg-warn',
  pending: 'bg-muted/50',
  skipped: 'bg-muted/50',
  cancelled: 'bg-muted',
};

/** A dot and a word: status never relies on colour alone. */
export function Status({ value }: { value: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <span aria-hidden className={`size-2 rounded-full ${STATUS_COLOR[value] ?? 'bg-muted'}`} />
      {titleCase(value)}
    </span>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="px-4 py-10 text-center">
      <p className="font-medium">{title}</p>
      {children ? <p className="mx-auto mt-1 max-w-md text-muted">{children}</p> : null}
    </div>
  );
}

export function ErrorNote({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-bad/40 bg-panel px-4 py-3">
      <span className="text-bad">{error instanceof Error ? error.message : String(error)}</span>
      {onRetry ? <Button onClick={onRetry}>Try again</Button> : null}
    </div>
  );
}

export function Skeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="space-y-2 p-4">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="h-4 animate-pulse rounded bg-line" style={{ width: `${90 - i * 12}%` }} />
      ))}
    </div>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap justify-between gap-x-4 py-1">
      <dt className="text-muted">{label}</dt>
      <dd className="min-w-0 break-words text-right">{children}</dd>
    </div>
  );
}

export function Tabs<T extends string>({ value, options, onChange }: { value: T; options: { key: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div role="tablist" className="flex flex-wrap gap-1">
      {options.map((o) => (
        <button
          key={o.key}
          type="button"
          role="tab"
          aria-selected={value === o.key}
          onClick={() => onChange(o.key)}
          className={`rounded-md px-2.5 py-1 text-sm ${value === o.key ? 'bg-subtle font-semibold' : 'text-muted hover:text-ink'}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Code({ children }: { children: ReactNode }) {
  return <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-md bg-subtle p-3 font-mono text-xs">{children}</pre>;
}
