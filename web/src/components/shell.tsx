'use client';
import { useQuery } from '@tanstack/react-query';
import { Activity, BarChart3, Bot, ClipboardCheck, FlaskConical, Gauge, History, LayoutDashboard, ListTree, Menu, MessageSquare, PanelLeftClose, PanelLeftOpen, Settings, Timer } from 'lucide-react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';

import { api } from '~/lib/api';
import { API_URL } from '~/lib/config';

import { useSession } from './providers';
import { Button } from './ui';

export const NAV: { href: string; label: string; icon: typeof Activity; description: string; also?: string[] }[] = [
  { href: '/', label: 'Overview', icon: LayoutDashboard, description: 'System health, agent performance, and recent activity at a glance.' },
  { href: '/chat', label: 'Chat', icon: MessageSquare, description: 'Interact with AI agents, run workflows, and monitor execution in real time.' },
  { href: '/playground', label: 'Prompt Playground', icon: FlaskConical, description: 'Save, run and compare prompts' },
  { href: '/activity', label: 'Activity & Agents', icon: ListTree, description: 'Execution history, replay and agent performance', also: ['/executions', '/replay', '/performance', '/agents'] },
  { href: '/evaluations', label: 'Evaluations', icon: ClipboardCheck, description: 'Datasets and benchmark runs' },
  { href: '/analytics', label: 'Analytics', icon: BarChart3, description: 'Reliability and speed' },
  { href: '/usage', label: 'Usage', icon: Gauge, description: 'Tokens, cost and provider quota' },
  { href: '/settings', label: 'Settings', icon: Settings, description: 'Account, connection and appearance' },
];

/** Places a page can put its own controls in the header: after the title, and before the connection status. */
const Slots = createContext<{ leading: HTMLElement | null; trailing: HTMLElement | null }>({ leading: null, trailing: null });
export const useHeaderSlots = () => useContext(Slots);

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
  const [leading, setLeading] = useState<HTMLElement | null>(null);
  const [trailing, setTrailing] = useState<HTMLElement | null>(null);
  useEffect(() => setOpen(false), [path]);

  const prefixes = (n: (typeof NAV)[number]) => [n.href, ...(n.also ?? [])];
  const current = NAV.find((n) => (n.href === '/' ? path === '/' : prefixes(n).some((p) => path.startsWith(p)))) ?? NAV[0];
  // A page under the section (e.g. /executions/exec_1) shows the rest of its address as the breadcrumb tail.
  const root = current.href === '/' ? null : prefixes(current).find((p) => path.startsWith(p));
  const detail = root && path !== root && path !== current.href ? decodeURIComponent(path.slice(root.length + 1)) : null;

  return (
    <div className="flex h-dvh overflow-hidden">
      {open ? <button type="button" aria-label="Close navigation" className="fixed inset-0 z-20 bg-black/40 lg:hidden" onClick={() => setOpen(false)} /> : null}
      <aside
        className={`${open ? 'flex' : 'hidden'} fixed inset-y-0 left-0 z-30 w-56 flex-col border-r border-line bg-panel lg:static lg:flex ${collapsed ? 'lg:w-14' : 'lg:w-56'}`}>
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
              className={`flex items-center gap-2.5 rounded-md px-2.5 py-1.5 ${current.href === href ? 'bg-accent-soft font-medium text-accent' : 'text-muted hover:bg-subtle hover:text-ink'}`}>
              <Icon aria-hidden className="size-4 shrink-0" />
              <span className={collapsed ? 'lg:sr-only' : ''}>{label}</span>
            </Link>
          ))}
        </nav>
        <div className="border-t border-line p-2">
          {user ? (
            <details className="group relative">
              <summary className="flex cursor-pointer list-none items-center gap-2.5 rounded-md px-2 py-1.5 hover:bg-subtle">
                <span aria-hidden className="flex size-7 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent">
                  {user.name.slice(0, 1).toUpperCase()}
                </span>
                <span className={`min-w-0 truncate ${collapsed ? 'lg:sr-only' : ''}`}>{user.name}</span>
              </summary>
              <div className="absolute bottom-full left-0 z-40 mb-1 w-48 rounded-md border border-line bg-panel p-1 shadow-md">
                <Link href="/settings" className="block rounded px-2 py-1.5 hover:bg-subtle">
                  Account settings
                </Link>
                <button type="button" className="block w-full rounded px-2 py-1.5 text-left hover:bg-subtle" onClick={signOut}>
                  Sign out
                </button>
              </div>
            </details>
          ) : (
            <span className={`block rounded-md px-2 py-1 text-xs text-muted ${collapsed ? 'lg:sr-only' : ''}`} title="The backend is in development mode without sign-in">
              Local · no sign-in
            </span>
          )}
        </div>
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
            <div ref={setLeading} className="flex items-center gap-2" />
          </div>
          <div className="flex items-center gap-3">
            <div ref={setTrailing} className="flex items-center gap-2" />
            <ConnectionStatus />
          </div>
        </header>
        <main className="min-h-0 flex-1 overflow-auto p-4 lg:p-6">
          <Slots.Provider value={{ leading, trailing }}>{children}</Slots.Provider>
        </main>
      </div>
    </div>
  );
}
