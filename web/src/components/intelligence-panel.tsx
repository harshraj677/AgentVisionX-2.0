'use client';
/** The execution intelligence panel under the conversation: six tabs, with minimize, maximize and restore inside the
 *  chat workspace. It only reads the execution; collapsing it changes nothing about the run or its live connection. */
import { Activity, ChevronUp, CircleDollarSign, Cpu, FileText, Link2, Maximize2, Minimize2, Minus, ScrollText, TrendingDown } from 'lucide-react';

import type { FollowState } from '@/services/executionFollower';
import type { ExecutionSnapshot } from '@/types/execution';

import { formatCount, formatDuration } from '~/lib/format';
import { finished, logText, useMetrics } from '~/lib/intelligence';
import { money } from '~/lib/lab';

import { LiveLogs } from './intelligence-logs';
import { CostTab, DetailsTab, Figures, ModelTab, OptimizationTab, SourcesTab } from './intelligence-tabs';
import { Status } from './ui';

export type PanelMode = 'min' | 'normal' | 'max';
export type PanelTab = 'logs' | 'cost' | 'details' | 'model' | 'optimization' | 'sources';

const TABS: { key: PanelTab; label: string; icon: typeof Activity }[] = [
  { key: 'logs', label: 'Live Logs', icon: ScrollText },
  { key: 'cost', label: 'Token & Cost Analysis', icon: CircleDollarSign },
  { key: 'details', label: 'Execution Details', icon: Activity },
  { key: 'model', label: 'Model & Provider', icon: Cpu },
  { key: 'optimization', label: 'Optimization', icon: TrendingDown },
  { key: 'sources', label: 'Sources', icon: Link2 },
];

const SIZE_BUTTON = 'inline-flex size-7 shrink-0 items-center justify-center rounded-md border border-line bg-panel text-muted hover:bg-subtle hover:text-ink';

interface Props {
  snapshot: ExecutionSnapshot;
  connection: FollowState['connection'];
  mode: PanelMode;
  onMode: (mode: PanelMode) => void;
  tab: PanelTab;
  onTab: (tab: PanelTab) => void;
  step: string | null;
  onStep: (nodeId: string | null) => void;
}

export function IntelligencePanel({ snapshot, connection, mode, onMode, tab, onTab, step, onStep }: Props) {
  const query = useMetrics(snapshot);
  const metrics = { data: query.data, loading: query.isLoading };
  const min = mode === 'min';
  const latest = snapshot.logs.at(-1);
  const size = min ? 'shrink-0' : mode === 'max' ? 'min-h-0 flex-1' : 'h-[clamp(14rem,52%,27rem)] shrink-0';

  const buttons = (
    <div className="flex shrink-0 items-center gap-1.5">
      {min ? (
        <button type="button" className={SIZE_BUTTON} aria-label="Restore panel" title="Restore panel" onClick={() => onMode('normal')}>
          <ChevronUp className="size-4" />
        </button>
      ) : (
        <button type="button" className={SIZE_BUTTON} aria-label="Minimize panel" title="Minimize panel (the execution keeps running)" onClick={() => onMode('min')}>
          <Minus className="size-4" />
        </button>
      )}
      {mode === 'max' ? (
        <button type="button" className={SIZE_BUTTON} aria-label="Restore panel" title="Restore panel size" onClick={() => onMode('normal')}>
          <Minimize2 className="size-3.5" />
        </button>
      ) : (
        <button type="button" className={SIZE_BUTTON} aria-label="Maximize panel" title="Maximize panel in the chat workspace" onClick={() => onMode('max')}>
          <Maximize2 className="size-3.5" />
        </button>
      )}
    </div>
  );

  return (
    <section aria-label="Execution intelligence" data-mode={mode} className={`mx-3 mb-2 flex min-w-0 flex-col overflow-hidden rounded-md border border-line bg-panel transition-[height] duration-150 lg:mx-5 ${size}`}>
      {min ? (
        <div className="flex items-center gap-3 px-3 py-1.5">
          <FileText aria-hidden className="size-4 shrink-0 text-accent" />
          <span className="whitespace-nowrap font-semibold">{TABS.find((t) => t.key === tab)!.label}</span>
          <Status value={snapshot.status} />
          <span className="hidden whitespace-nowrap text-xs tabular-nums text-muted md:inline">
            {finished(snapshot) && snapshot.duration_ms != null ? formatDuration(snapshot.duration_ms) : 'Running'}
            {query.data?.totals.total_tokens != null ? ` · ${formatCount(query.data.totals.total_tokens)} tokens` : ''}
            {query.data?.totals.estimated_cost != null ? ` · ${money(query.data.totals.estimated_cost, query.data.currency)} est.` : ''}
          </span>
          <span data-testid="latest-log" className="min-w-0 flex-1 truncate font-mono text-xs text-muted">
            {latest ? logText(snapshot, latest) : ''}
          </span>
          {buttons}
        </div>
      ) : (
        <div className="flex shrink-0 items-center gap-2 border-b border-line pr-2">
          <div role="tablist" aria-label="Execution intelligence" className="flex min-w-0 flex-1 overflow-x-auto">
            {TABS.map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={tab === key}
                title={label}
                onClick={() => onTab(key)}
                className={`flex flex-1 items-center justify-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${tab === key ? 'border-accent bg-accent-soft text-accent' : 'border-transparent text-muted hover:text-ink'}`}>
                <Icon aria-hidden className="size-4 shrink-0" />
                {label}
              </button>
            ))}
          </div>
          {buttons}
        </div>
      )}
      <div role="tabpanel" hidden={min} className="@container min-h-0 flex-1">
        {/* Always mounted, so log filters, pause and scroll position survive tab switches and minimizing. */}
        <div hidden={tab !== 'logs'} className="h-full overflow-auto @4xl:overflow-hidden">
          <div className="grid h-full @4xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <div className="h-72 min-h-0 min-w-0 @4xl:h-full @4xl:border-r @4xl:border-line">
              <LiveLogs snapshot={snapshot} connection={connection} step={step} onStep={onStep} onOpenStep={() => onTab('details')} visible={!min && tab === 'logs'} />
            </div>
            <div className="min-w-0 @4xl:h-full @4xl:overflow-auto">{tab === 'logs' && !min ? <Figures metrics={metrics} snapshot={snapshot} /> : null}</div>
          </div>
        </div>
        {tab !== 'logs' && !min ? (
          <div key={tab} className="h-full overflow-auto">
            {tab === 'cost' ? <CostTab metrics={metrics} snapshot={snapshot} /> : null}
            {tab === 'details' ? <DetailsTab snapshot={snapshot} step={step} onStep={onStep} /> : null}
            {tab === 'model' ? <ModelTab metrics={metrics} snapshot={snapshot} /> : null}
            {tab === 'optimization' ? <OptimizationTab metrics={metrics} snapshot={snapshot} /> : null}
            {tab === 'sources' ? <SourcesTab snapshot={snapshot} /> : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
