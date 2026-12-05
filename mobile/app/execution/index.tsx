import { useRouter } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, FlatList, Pressable, RefreshControl, StyleSheet, Text, View } from 'react-native';

import { AppHeader } from '@/components/AppHeader';
import { Button } from '@/components/Button';
import { ErrorBanner } from '@/components/ErrorBanner';
import { Screen } from '@/components/Screen';
import { colors, font, radius, spacing } from '@/constants/theme';
import { getExecutions } from '@/services/api';
import { formatDuration } from '@/services/executionState';
import type { ExecutionList, ExecutionSummary } from '@/types/execution';

const PAGE = 20;

/** Executions stored on the server, the same ones the web app lists. Opening one reads it; nothing is run again. */
export default function ServerHistoryScreen() {
  const router = useRouter();
  const [rows, setRows] = useState<ExecutionSummary[]>([]);
  const [info, setInfo] = useState<ExecutionList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);

  const load = useCallback(async (offset: number) => {
    setBusy(true);
    try {
      const page = await getExecutions(PAGE, offset);
      setInfo(page);
      setRows((old) => (offset ? [...old, ...page.executions.filter((e) => !old.some((o) => o.execution_id === e.execution_id))] : page.executions));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the history.');
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    load(0);
  }, [load]);

  return (
    <Screen>
      <AppHeader title="Server history" subtitle={info && !info.persisted ? 'Held in server memory only' : undefined} />
      <FlatList
        data={rows}
        keyExtractor={(e) => e.execution_id}
        contentContainerStyle={styles.list}
        refreshControl={<RefreshControl refreshing={busy && rows.length > 0} onRefresh={() => load(0)} />}
        ListHeaderComponent={error ? <ErrorBanner message={error} /> : undefined}
        ListEmptyComponent={
          busy ? (
            <ActivityIndicator color={colors.primary} style={styles.empty} />
          ) : error ? (
            <Button label="Try again" onPress={() => load(0)} />
          ) : (
            <Text style={[font.small, styles.empty]}>No executions recorded for you yet.</Text>
          )
        }
        ListFooterComponent={
          info && rows.length < info.total ? <Button label={busy ? 'Loading…' : 'Show older'} variant="secondary" onPress={() => !busy && load(rows.length)} /> : undefined
        }
        renderItem={({ item }) => (
          <Pressable
            accessibilityRole="button"
            style={styles.item}
            onPress={() => router.push({ pathname: '/execution/[id]', params: { id: item.execution_id } })}>
            <Text style={styles.title} numberOfLines={2}>
              {item.query ?? 'Query not recorded (it did not pass the privacy check)'}
            </Text>
            <View style={styles.row}>
              <Text style={[font.small, item.status === 'failed' && { color: colors.danger }]}>{item.status}</Text>
              <Text style={font.small}>
                {new Date(item.created_at).toLocaleString()}
                {item.duration_ms != null ? ` · ${formatDuration(item.duration_ms)}` : ''}
                {item.usage?.total_tokens != null ? ` · ${item.usage.total_tokens} tokens` : ''}
              </Text>
            </View>
          </Pressable>
        )}
      />
    </Screen>
  );
}

const styles = StyleSheet.create({
  list: { padding: spacing.lg },
  empty: { textAlign: 'center', marginTop: spacing.xxl },
  item: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    padding: spacing.lg,
    marginBottom: spacing.sm,
    gap: spacing.xs,
  },
  row: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.md, flexWrap: 'wrap' },
  title: { fontSize: 15, fontWeight: '600', color: colors.text },
});
