'use client';
/** Activity & Agents: execution history, replay, agent performance and the agent list in one place. The tab is kept in
 *  the address (?tab=) so each view can be linked and the back button works. */
import { useRouter, useSearchParams } from 'next/navigation';

import { AgentPerformance } from './agent-performance';
import { AgentsList } from './agents-list';
import { ExecutionHistory } from './execution-history';
import { ReplayPicker } from './replay-picker';
import { Tabs } from './ui';

const TABS = [
  { key: 'history', label: 'Execution History' },
  { key: 'replay', label: 'Replay' },
  { key: 'performance', label: 'Agent Performance' },
  { key: 'agents', label: 'Agents' },
] as const;
type Tab = (typeof TABS)[number]['key'];

export function Activity() {
  const router = useRouter();
  const params = useSearchParams();
  const asked = params.get('tab');
  const tab: Tab = TABS.some((t) => t.key === asked) ? (asked as Tab) : 'history';
  return (
    <div className="space-y-4">
      <Tabs value={tab} options={[...TABS]} onChange={(key) => router.replace(`/activity?tab=${key}`)} />
      {tab === 'history' ? <ExecutionHistory /> : null}
      {tab === 'replay' ? <ReplayPicker /> : null}
      {tab === 'performance' ? <AgentPerformance /> : null}
      {tab === 'agents' ? <AgentsList /> : null}
    </div>
  );
}
