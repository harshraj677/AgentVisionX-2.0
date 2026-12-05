import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { colors, radius, spacing } from '@/constants/theme';
import { useExecution } from '@/hooks/useExecution';
import { nodeAppearance, summaryOf } from '@/services/executionState';

import { TONE } from './statusStyle';

/** Compact live view of an execution; tapping opens the full graph. One dot per real node. */
export function ExecutionProgressCard({ executionId }: { executionId: string }) {
  const router = useRouter();
  const { snapshot, error, connection } = useExecution(executionId);
  const summary = snapshot
    ? summaryOf(snapshot)
    : error
      ? error.code === 'execution_not_found'
        ? 'Graph no longer available'
        : 'Graph could not be loaded'
      : 'Loading graph…';
  const note =
    connection === 'offline'
      ? 'Connection lost · retrying'
      : error && snapshot && snapshot.status === 'running'
        ? 'Updates stopped'
        : 'View execution graph';
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${summary}. ${note}`}
      accessibilityLiveRegion="polite"
      onPress={() => router.push({ pathname: '/execution/[id]', params: { id: executionId } })}
      style={styles.card}>
      {!snapshot && !error ? <ActivityIndicator size="small" color={colors.primary} /> : <Ionicons name="git-network-outline" size={20} color={colors.primary} />}
      <View style={styles.text}>
        <Text style={styles.summary} numberOfLines={2}>
          {summary}
        </Text>
        {snapshot ? (
          <View style={styles.dots}>
            {snapshot.nodes.map((n) => {
              const tone = TONE[nodeAppearance(n.status).tone];
              const filled = n.status === 'completed' || n.status === 'failed' || n.status === 'running';
              return <View key={n.id} style={[styles.dot, { backgroundColor: filled ? tone.color : colors.border }]} />;
            })}
          </View>
        ) : null}
        <Text style={styles.note}>{note}</Text>
      </View>
      <Ionicons name="chevron-forward" size={18} color={colors.textMuted} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    padding: spacing.md,
    marginVertical: spacing.xs,
  },
  text: { flex: 1, gap: 4 },
  summary: { fontSize: 14, fontWeight: '600', color: colors.text },
  dots: { flexDirection: 'row', gap: 4 },
  dot: { flex: 1, height: 4, borderRadius: 2 },
  note: { fontSize: 12, color: colors.primary },
});
