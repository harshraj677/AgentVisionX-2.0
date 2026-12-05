'use client';
/** Plain labelled form controls and the privacy confirmation shared by the saving screens. */
import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from 'react';

import { needsConfirmation } from '~/lib/lab';

import { Button, ErrorNote } from './ui';

const BOX = 'w-full rounded-md border border-line bg-panel px-2.5 py-1.5';

export function Labelled({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block min-w-0">
      <span className="mb-1 block text-xs font-semibold text-muted">{label}</span>
      {children}
    </label>
  );
}
export const Input = (props: InputHTMLAttributes<HTMLInputElement>) => <input {...props} className={BOX} />;
export const Select = (props: SelectHTMLAttributes<HTMLSelectElement>) => <select {...props} className={BOX} />;
export const Area = (props: TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea {...props} className={`${BOX} resize-y`} />;

/** An error, or, for a privacy warning, the choice to continue. */
export function Problem({ error, onConfirm }: { error: unknown; onConfirm: () => void }) {
  if (!error) return null;
  if (!needsConfirmation(error)) return <ErrorNote error={error} />;
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warn/50 bg-panel px-4 py-3">
      <span>{(error as Error).message}</span>
      <Button onClick={onConfirm}>Continue anyway</Button>
    </div>
  );
}
