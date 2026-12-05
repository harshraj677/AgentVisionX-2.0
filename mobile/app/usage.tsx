import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { AppHeader, HeaderIconButton } from '@/components/AppHeader';
import { Button } from '@/components/Button';
import { Card } from '@/components/Card';
import { ErrorBanner } from '@/components/ErrorBanner';
import { Screen } from '@/components/Screen';
import { colors, font, radius, spacing } from '@/constants/theme';
import { getAgentRegistry, getUsageAgents, getUsageExecutions, getUsageHistory, getUsageSummary } from '@/services/api';
import { formatDuration, formatTime } from '@/services/executionState';
import { agentBars, agentCards, formatCount, historyBars, missingNote, quotaView, tokenText, type Bar } from '@/services/usageView';
import type { AgentInfo, AgentUsage, UsageBucket, UsageBucketSize, UsageExecution, UsageSummary } from '@/types/usage';

type IconName = keyof typeof Ionicons.glyphMap;
const ICONS: Record<string, IconName> = {
  search: 'search',
  research: 'library',
  analysis: 'analytics',
  writing: 'create',
  quality: 'shield-checkmark',
  router: 'git-branch',
};
const SIZES: { key: UsageBucketSize; label: string }[] = [
  { key: 'day', label: 'Daily' },
  { key: 'week', label: 'Weekly' },
  { key: 'month', label: 'Monthly' },
];
const PAGE = 20;

interface Data {
  summary: UsageSummary;
  agents: AgentUsage[];
  registry: AgentInfo[];
  executions: UsageExecution[];
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <View>
      <Text style={styles.section}>{title}</Text>
      {children}
    </View>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <Card style={styles.tile}>
      <Text style={font.small}>{label}</Text>
      <Text style={styles.tileValue} numberOfLines={1} adjustsFontSizeToFit>
        {value}
      </Text>
    </Card>
  );
}

function Bars({ bars, empty }: { bars: Bar[]; empty: string }) {
  if (!bars.length) return <Text style={font.small}>{empty}</Text>;
  return (
    <View style={styles.gap}>
      {bars.map((b) => (
        <View key={b.key} accessible accessibilityLabel={`${b.label}: ${b.value}`}>
          <View style={styles.row}>
            <Text style={font.small}>{b.label}</Text>
            <Text style={[font.small, styles.right]}>{b.value}</Text>
          </View>
          <View style={styles.track}>
            <View style={[styles.fill, { width: `${Math.round(b.size * 100)}%` }]} />
          </View>
        </View>
      ))}
    </View>
  );
}

export default function UsageScreen() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [size, setSize] = useState<UsageBucketSize>('day');
  const [history, setHistory] = useState<{ size: UsageBucketSize; buckets: UsageBucket[] } | null>(null);
  const [historyFailed, setHistoryFailed] = useState(false);
  const [more, setMore] = useState(false);
  const [version, setVersion] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [summary, agents, registry, executions] = await Promise.all([
        getUsageSummary(),
        getUsageAgents(),
        getAgentRegistry(),
        getUsageExecutions(PAGE, 0),
      ]);
      setData({ summary, agents: agents.agents, registry: registry.agents, executions: executions.executions });
      setMore(executions.executions.length === PAGE);
      setVersion((v) => v + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Usage could not be loaded.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    let current = true;
    setHistoryFailed(false);
    getUsageHistory(size, -new Date().getTimezoneOffset())
      .then((h) => current && setHistory({ size, buckets: h.buckets }))
      .catch(() => current && setHistoryFailed(true));
    return () => {
      current = false;
    };
  }, [size, version]);

  const loadMore = async () => {
    if (!data) return;
    try {
      const next = await getUsageExecutions(PAGE, data.executions.length);
      const known = new Set(data.executions.map((e) => e.execution_id));
      setData({ ...data, executions: [...data.executions, ...next.executions.filter((e) => !known.has(e.execution_id))] });
      setMore(next.executions.length === PAGE);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'More history could not be loaded.');
    }
  };

  const s = data?.summary;
  const empty = s && s.totals.model_calls === 0 && s.executions.total === 0;

  return (
    <Screen edges={['top', 'left', 'right']}>
      <AppHeader
        title="AI Usage & Agents"
        subtitle="Recorded by your AgentVision backend"
        right={<HeaderIconButton icon="arrow-back" label="Back to settings" onPress={() => router.back()} />}
      />
      <ScrollView
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + spacing.xxl }]}
        refreshControl={<RefreshControl refreshing={loading && !!data} onRefresh={() => void load()} />}>
        {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
        {loading && !data ? <ActivityIndicator color={colors.primary} style={styles.loading} /> : null}
        {data && s ? (
          <>
            {empty ? (
              <Card>
                <Text style={font.body}>No usage recorded yet. Send a message in Chat, then pull down to refresh.</Text>
              </Card>
            ) : null}

            <Section title="OVERVIEW (THIS APP'S CONSUMPTION)">
              <View style={styles.tiles}>
                <Tile label="Total tokens" value={tokenText(s.totals.total_tokens, s.totals.model_calls)} />
                <Tile label="Executions" value={formatCount(s.executions.total)} />
                <Tile label="Input tokens" value={tokenText(s.totals.input_tokens, s.totals.model_calls)} />
                <Tile label="Output tokens" value={tokenText(s.totals.output_tokens, s.totals.model_calls)} />
              </View>
              <Text style={font.small}>
                {s.executions.completed} completed · {s.executions.failed} failed · {s.executions.cancelled} cancelled ·{' '}
                {s.totals.model_calls} model calls
              </Text>
              {missingNote(s.totals) ? <Text style={[font.small, { color: colors.warning }]}>{missingNote(s.totals)}</Text> : null}
              {s.tracking_since ? <Text style={font.small}>Counted since {s.tracking_since.slice(0, 10)} (UTC).</Text> : null}
              {s.persistence === 'memory' ? (
                <Text style={[font.small, { color: colors.warning }]}>
                  The server is keeping usage in memory only; it is lost on restart.
                </Text>
              ) : null}
              {s.models.map((m) => (
                <Text key={`${m.provider}/${m.model}`} style={font.small}>
                  {m.provider} · {m.model}: {tokenText(m.total_tokens, m.model_calls)} tokens, {m.model_calls} calls
                </Text>
              ))}
            </Section>

            <Section title="PROVIDER QUOTA">
              <Card style={styles.gap}>
                {s.quota.map((q) => {
                  const view = quotaView(q);
                  return (
                    <View key={q.provider}>
                      <Text style={styles.name}>{view.title}</Text>
                      {view.figures ? <Text style={font.body}>{view.figures}</Text> : null}
                      {view.fraction != null ? (
                        <View style={styles.track}>
                          <View style={[styles.fill, { width: `${Math.round(view.fraction * 100)}%` }]} />
                        </View>
                      ) : null}
                      <Text style={font.small}>{view.message}</Text>
                    </View>
                  );
                })}
                <Text style={font.small}>
                  Rate limits: {s.rate_limit_errors} of your model calls were refused for rate limiting. The token figures
                  on this screen are this app's own consumption, not a remaining balance.
                </Text>
              </Card>
            </Section>

            <Section title="USAGE OVER TIME">
              <Card style={styles.gap}>
                <View style={styles.tabs}>
                  {SIZES.map((o) => (
                    <Pressable
                      key={o.key}
                      accessibilityRole="button"
                      accessibilityState={{ selected: size === o.key }}
                      style={[styles.tab, size === o.key && styles.tabOn]}
                      onPress={() => setSize(o.key)}>
                      <Text style={[styles.tabText, size === o.key && { color: colors.textOnPrimary }]}>{o.label}</Text>
                    </Pressable>
                  ))}
                </View>
                {historyFailed ? (
                  <Text style={[font.small, { color: colors.danger }]}>The chart could not be loaded. Pull down to retry.</Text>
                ) : history?.size === size ? (
                  <Bars bars={historyBars(history.buckets, size)} empty="No activity recorded yet." />
                ) : (
                  <ActivityIndicator color={colors.primary} />
                )}
              </Card>
            </Section>

            <Section title="TOKENS BY AGENT">
              <Card>
                <Bars bars={agentBars(data.agents)} empty="No agent usage yet." />
              </Card>
            </Section>

            <Section title="AGENTS">
              <View style={styles.gap}>
                {agentCards(data.agents, data.registry).map((a) => (
                  <Card key={a.id}>
                    <View style={styles.agentHead}>
                      <View style={styles.icon}>
                        <Ionicons name={ICONS[a.id] ?? 'cube'} size={18} color={colors.primary} />
                      </View>
                      <Text style={[styles.name, styles.flex]}>{a.name}</Text>
                      {a.enabled != null ? (
                        <Text style={[font.small, { color: a.enabled ? colors.success : colors.danger }]}>
                          {a.enabled ? 'Enabled' : 'Disabled'}
                        </Text>
                      ) : null}
                    </View>
                    <Text style={font.small}>{a.purpose}</Text>
                    {a.description ? <Text style={font.small}>{a.description}</Text> : null}
                    {a.model ? <Text style={font.small}>Provider and model: {a.model}</Text> : null}
                    {a.disabledReason ? <Text style={[font.small, { color: colors.danger }]}>{a.disabledReason}</Text> : null}
                    <Text style={styles.stat}>
                      {a.runs} runs · {a.outcome} · average {a.averageTime}
                    </Text>
                    <Text style={styles.stat}>
                      {a.usesModel ? `Input ${a.input} · Output ${a.output} · Total ${a.total}` : 'Uses no model tokens'}
                    </Text>
                    {a.note ? <Text style={[font.small, { color: colors.warning }]}>{a.note}</Text> : null}
                  </Card>
                ))}
              </View>
            </Section>

            <Section title="EXECUTION HISTORY">
              <Card style={styles.gap}>
                {data.executions.length === 0 ? <Text style={font.small}>No executions yet.</Text> : null}
                {data.executions.map((e) => (
                  <View key={e.execution_id}>
                    <View style={styles.row}>
                      <Text style={styles.stat}>
                        {e.category?.replace(/_/g, ' ') ?? e.workflow} · {e.status}
                      </Text>
                      <Text style={[font.small, styles.right]}>
                        {new Date(e.started_at).toLocaleDateString()} {formatTime(e.started_at).slice(0, 5)}
                      </Text>
                    </View>
                    <Text style={font.small}>
                      {e.agents.length ? `${e.agents.join(' → ')} · ` : ''}
                      {tokenText(e.total_tokens, e.model_calls)} tokens{e.calls_without_usage ? ' (partial)' : ''} ·{' '}
                      {formatDuration(e.duration_ms)}
                    </Text>
                  </View>
                ))}
                {more ? <Button label="Load more" variant="secondary" onPress={() => void loadMore()} /> : null}
              </Card>
            </Section>
          </>
        ) : null}
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  content: { padding: spacing.lg },
  loading: { marginTop: spacing.xxl },
  section: { ...font.label, marginTop: spacing.xl, marginBottom: spacing.sm, marginLeft: spacing.xs },
  gap: { gap: spacing.md },
  tiles: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm, marginBottom: spacing.sm },
  tile: { flexGrow: 1, flexBasis: '45%' },
  tileValue: { fontSize: 22, fontWeight: '700', color: colors.primary, marginTop: spacing.xs },
  row: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.sm },
  right: { textAlign: 'right', flexShrink: 1 },
  track: { height: 8, borderRadius: radius.pill, backgroundColor: colors.surfaceMuted, overflow: 'hidden', marginTop: 4 },
  fill: { height: 8, borderRadius: radius.pill, backgroundColor: colors.primary },
  tabs: { flexDirection: 'row', gap: spacing.sm },
  tab: { flex: 1, alignItems: 'center', paddingVertical: spacing.sm, borderRadius: radius.pill, backgroundColor: colors.primarySoft },
  tabOn: { backgroundColor: colors.primary },
  tabText: { fontSize: 13, fontWeight: '600', color: colors.primary },
  agentHead: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, marginBottom: spacing.xs },
  icon: { width: 32, height: 32, borderRadius: radius.sm, backgroundColor: colors.primarySoft, alignItems: 'center', justifyContent: 'center' },
  name: { fontSize: 16, fontWeight: '600', color: colors.text },
  stat: { fontSize: 13, lineHeight: 19, color: colors.text, marginTop: 2, flexShrink: 1 },
});
