'use client';
import { useQuery } from '@tanstack/react-query';
import { Activity, BarChart3, Bot, ClipboardCheck, FlaskConical, Gauge, History, LayoutDashboard, ListTree, Menu, MessageSquare, PanelLeftClose, PanelLeftOpen, Settings, Timer, Workflow } from 'lucide-react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState, type ReactNode } from 'react';

import { api } from '~/lib/api';
import { API_URL } from '~/lib/config';

import { useSession } from './providers';
import { Button } from './ui';

export const NAV = [
  { href: '/', label: 'Overview', icon: LayoutDashboard, description: 'System health and recent activity' },
  { href: '/chat', label: 'Chat', icon: MessageSquare, description: 'Agents are chosen automatically' },
  { href: '/playground', label: 'Prompt Playground', icon: FlaskConical, description: 'Save, run and compare prompts' },
  { href: '/executions', label: 'Executions', icon: ListTree, description: 'Runs and their traces' },
  { href: '/replay', label: 'Execution Replay', icon: History, description: 'Step through a recorded run' },
  { href: '/workflow', label: 'Workflow', icon: Workflow, description: 'Live execution graph' },
  { href: '/agents', label: 'Agents', icon: Bot, description: 'The five fixed agents' },
  { href: '/performance', label: 'Agent Performance', icon: Timer, description: 'Recorded figures per agent' },
  { href: '/evaluations', label: 'Evaluations', icon: ClipboardCheck, description: 'Datasets and benchmark runs' },
  { href: '/analytics', label: 'Analytics', icon: BarChart3, description: 'Reliability and speed' },
  { href: '/usage', label: 'Usage', icon: Gauge, description: 'Tokens, cost and provider quota' },
  { href: '/settings', label: 'Settings', icon: Settings, description: 'Account, connection and appearance' },
];

export function useHealth() {
  return useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 20_000, retry: false });
}

export function ConnectionStatus() {
  const health = useHealth();
  const [label, color] = health.data ? ['Backend connected', 'bg-ok'] : health.error ? ['Backend unreachable', 'bg-bad'] : ['Checking…', 'bg-muted'];
  return (
    <span role="status" title={API_URL} className="inline-flex items-center gap-1.5 text-xs text-muted">
      <span aria-hidden className={`size-2 rounded-full ${color}`} />
      <span className="hidden sm:inline">{label}</span>
      <span className="sr-only sm:hidden">{label}</span>
    </span>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const { user, signOut } = useSession();
  const [collapsed, setCollapsed] = useState(false);
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [path]);

  const current = NAV.find((n) => (n.href === '/' ? path === '/' : path.startsWith(n.href))) ?? NAV[0];
  const detail = path !== current.href && current.href !== '/' ? decodeURIComponent(path.slice(current.href.length + 1)) : null;

  return (
    <div className="flex h-dvh overflow-hidden">
      {open ? <button type="button" aria-label="Close navigation" className="fixed inset-0 z-20 bg-black/40 lg:hidden" onClick={() => setOpen(false)} /> : null}
      <aside
        className={`${open ? 'flex' : 'hidden'} fixed inset-y-0 left-0 z-30 w-56 flex-col border-r border-line bg-subtle lg:static lg:flex ${collapsed ? 'lg:w-14' : 'lg:w-56'}`}>
        <div className="flex h-12 items-center gap-2 border-b border-line px-4 font-semibold">
          <Activity aria-hidden className="size-4 shrink-0 text-accent" />
          <span className={collapsed ? 'lg:hidden' : ''}>AgentVision X</span>
        </div>
        <nav aria-label="Main" className="flex-1 space-y-0.5 overflow-y-auto p-2">
          {NAV.map(({ href, label, icon: Icon }) => (
            <Link
              key={href}
              href={href}
              title={label}
              aria-current={current.href === href ? 'page' : undefined}
              className={`flex items-center gap-2.5 rounded-md px-2.5 py-1.5 ${current.href === href ? 'bg-panel font-semibold shadow-xs' : 'text-muted hover:text-ink'}`}>
              <Icon aria-hidden className="size-4 shrink-0" />
              <span className={collapsed ? 'lg:sr-only' : ''}>{label}</span>
            </Link>
          ))}
        </nav>
        <Button variant="ghost" className="m-2 hidden lg:inline-flex" aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} onClick={() => setCollapsed((v) => !v)}>
          {collapsed ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
        </Button>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center justify-between gap-3 border-b border-line bg-panel px-4">
          <div className="flex min-w-0 items-center gap-3">
            <Button variant="ghost" className="lg:hidden" aria-label="Open navigation" onClick={() => setOpen(true)}>
              <Menu className="size-4" />
            </Button>
            <nav aria-label="Breadcrumb" className="flex min-w-0 items-baseline gap-2">
              {detail ? (
                <>
                  <Link href={current.href} className="text-muted hover:text-ink">
                    {current.label}
                  </Link>
                  <span className="text-muted">/</span>
                  <h1 className="truncate font-semibold">{detail}</h1>
                </>
              ) : (
                <>
                  <h1 className="font-semibold">{current.label}</h1>
                  <p className="hidden truncate text-muted md:block">{current.description}</p>
                </>
              )}
            </nav>
          </div>
          <div className="flex items-center gap-3">
            <ConnectionStatus />
            {user ? (
              <details className="relative">
                <summary className="cursor-pointer list-none rounded-md border border-line px-2.5 py-1">{user.name}</summary>
                <div className="absolute right-0 z-40 mt-1 w-44 rounded-md border border-line bg-panel p-1 shadow-md">
                  <Link href="/settings" className="block rounded px-2 py-1.5 hover:bg-subtle">
                    Account settings
                  </Link>
                  <button type="button" className="block w-full rounded px-2 py-1.5 text-left hover:bg-subtle" onClick={signOut}>
                    Sign out
                  </button>
                </div>
              </details>
            ) : (
              <span className="rounded-md border border-line px-2 py-0.5 text-xs text-muted" title="The backend is in development mode without sign-in">
                Local · no sign-in
              </span>
            )}
          </div>
        </header>
        <main className="min-h-0 flex-1 overflow-auto p-4 lg:p-6">{children}</main>
      </div>
    </div>
  );
}
