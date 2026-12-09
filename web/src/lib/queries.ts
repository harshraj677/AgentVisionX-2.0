'use client';
import { useQuery } from '@tanstack/react-query';

import type { UsageBucketSize } from '@/types/usage';

import { api } from './api';
import { mergeExecutions } from './executions';

const EVERY = 5000;

export function useExecutions() {
  return useQuery({
    queryKey: ['executions'],
    queryFn: async () => {
      const [live, recorded] = await Promise.all([api.executions({ limit: 200 }), api.usageExecutions(100)]);
      return { rows: mergeExecutions(live.executions, recorded.executions), recorded: recorded.executions, ttlSeconds: live.ttl_seconds, persisted: live.persisted, retentionDays: live.retention_days, total: live.total };
    },
    refetchInterval: EVERY,
  });
}

export function useAgentsData() {
  return useQuery({
    queryKey: ['agents'],
    queryFn: async () => {
      const [registry, usage] = await Promise.all([api.agents(), api.usageAgents()]);
      return { registry: registry.agents, usage: usage.agents };
    },
    refetchInterval: 15_000,
  });
}

export const useHistory = (bucket: UsageBucketSize, limit = 14) =>
  useQuery({ queryKey: ['history', bucket, limit], queryFn: () => api.usageHistory(bucket, limit), refetchInterval: 15_000 });

export const useReady = () => useQuery({ queryKey: ['ready'], queryFn: api.ready, refetchInterval: 30_000, retry: false });

export const useSummary = () => useQuery({ queryKey: ['summary'], queryFn: api.usageSummary, refetchInterval: 15_000 });

export function useDashboard() {
  const summary = useSummary();
  const agents = useAgentsData();
  const executions = useExecutions();
  const history = useHistory('day');
  const all = [summary, agents, executions, history];
  return {
    error: all.find((q) => q.error && !q.data)?.error,
    refetch: () => all.forEach((q) => void q.refetch()),
    data:
      summary.data && agents.data && executions.data && history.data
        ? { summary: summary.data, agents: agents.data.usage, rows: executions.data.rows, history: history.data.buckets }
        : undefined,
  };
}
