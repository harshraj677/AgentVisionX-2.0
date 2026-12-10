'use client';
import Link from 'next/link';
import { useEffect, useState } from 'react';

import { ProviderSettings } from '~/components/provider-settings';
import { useSession } from '~/components/providers';
import { ConnectionStatus, useHealth } from '~/components/shell';
import { Button, Field, Panel, Tabs } from '~/components/ui';
import { API_URL, AUTH } from '~/lib/config';

type Theme = 'system' | 'light' | 'dark';
const THEMES: { key: Theme; label: string }[] = [
  { key: 'light', label: 'Light' },
  { key: 'dark', label: 'Dark' },
  { key: 'system', label: 'Match system' },
];

function applyTheme(theme: Theme) {
  const dark = theme === 'dark' || (theme === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.classList.toggle('dark', dark);
}

export default function SettingsPage() {
  const { user, signOut } = useSession();
  const health = useHealth();
  const [theme, setTheme] = useState<Theme>('light');
  useEffect(() => {
    const stored = localStorage.getItem('agentvision.theme');
    if (stored === 'dark' || stored === 'system') setTheme(stored);
  }, []);
  const change = (next: Theme) => {
    setTheme(next);
    localStorage.setItem('agentvision.theme', next);
    applyTheme(next);
  };

  return (
    <div className="max-w-2xl space-y-4">
      <Panel title="Account">
        <dl className="divide-y divide-line px-4 py-1">
          <Field label="Authentication">{AUTH ? 'Signed in with Auth0' : 'Off: local development without sign-in'}</Field>
          {user ? <Field label="Name">{user.name}</Field> : null}
          {user?.email ? <Field label="Email">{user.email}</Field> : null}
        </dl>
        {user ? (
          <div className="border-t border-line p-3">
            <Button onClick={signOut}>Sign out</Button>
          </div>
        ) : null}
      </Panel>
      <Panel title="Backend connection">
        <dl className="divide-y divide-line px-4 py-1">
          <Field label="Status">
            <ConnectionStatus />
          </Field>
          <Field label="Address">{API_URL}</Field>
          <Field label="Server version">{health.data?.version ?? '—'}</Field>
        </dl>
        <p className="border-t border-line px-4 py-2 text-xs text-muted">
          The address is set by NEXT_PUBLIC_API_URL when the web app is built. It cannot be changed here, so your sign-in
          token can never be sent elsewhere.
        </p>
      </Panel>
      <ProviderSettings />
      <Panel title="Appearance">
        <div className="px-4 py-3">
          <Tabs value={theme} options={THEMES} onChange={change} />
        </div>
      </Panel>
      <Panel title="Usage and limits">
        <div className="space-y-1 px-4 py-3">
          <Link href="/usage" className="text-accent">
            Open the usage dashboard
          </Link>
          <p className="text-muted">The application has no per-user token limit to configure. The server limits request rates.</p>
        </div>
      </Panel>
    </div>
  );
}
