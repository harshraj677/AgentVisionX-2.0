export { formatDuration, formatTime } from '@/services/executionState';
export { formatCount, tokenText } from '@/services/usageView';

export const formatDateTime = (iso: string | null | undefined): string => {
  const d = iso ? new Date(iso) : null;
  return d && !Number.isNaN(d.getTime())
    ? d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })
    : '—';
};

export const titleCase = (s: string) => s.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());

export const shortId = (id: string) => id.replace(/^exec_/, '').slice(0, 8);
