import { Ionicons } from '@expo/vector-icons';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { colors, radius, spacing } from '@/constants/theme';
import { formatDuration, nodeAppearance } from '@/services/executionState';
import type { EdgeStatus, ExecutionNode, ExecutionSnapshot } from '@/types/execution';

import { TONE } from './statusStyle';

const EDGE_COLOR: Record<EdgeStatus, string> = {
  pending: colors.border,
  active: colors.primary,
  completed: colors.success,
  skipped: colors.border,
};

function Connector({ status }: { status: EdgeStatus }) {
  return (
    <View style={styles.connector} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
      <View style={[styles.line, { backgroundColor: EDGE_COLOR[status], opacity: status === 'skipped' ? 0.5 : 1 }]} />
      <Ionicons name="caret-down" size={12} color={EDGE_COLOR[status]} style={styles.arrow} />
    </View>
  );
}

function GraphNode({ node, onPress }: { node: ExecutionNode; onPress: () => void }) {
  const look = nodeAppearance(node.status);
  const tone = TONE[look.tone];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${node.name}: ${look.label}`}
      accessibilityHint="Shows step details"
      accessibilityState={{ busy: node.status === 'running' }}
      onPress={onPress}
      style={({ pressed }) => [
        styles.node,
        { backgroundColor: tone.background, borderColor: tone.border },
        node.status === 'running' && styles.nodeRunning,
        node.status === 'skipped' && styles.nodeSkipped,
        pressed && styles.pressed,
      ]}>
      <View style={styles.icon}>
        {look.icon ? <Ionicons name={look.icon} size={22} color={tone.color} /> : <ActivityIndicator size="small" color={tone.color} />}
      </View>
      <View style={styles.text}>
        <Text style={styles.name}>{node.name}</Text>
        <Text style={[styles.meta, { color: tone.color }]}>
          {look.label}
          {node.duration_ms != null ? ` · ${formatDuration(node.duration_ms)}` : ''}
        </Text>
        {node.error ? (
          <Text style={styles.error} numberOfLines={2}>
            {node.error.message}
          </Text>
        ) : null}
      </View>
      <Ionicons name="chevron-forward" size={18} color={colors.textMuted} />
    </Pressable>
  );
}

/** A top-to-bottom graph that fits any phone width; the screen around it provides vertical scrolling.
 *  Both current workflows are linear, so each node has at most one incoming edge. */
export function ExecutionGraph({ snapshot, onSelect }: { snapshot: ExecutionSnapshot; onSelect: (nodeId: string) => void }) {
  return (
    <View>
      {snapshot.nodes.map((node) => {
        const incoming = snapshot.edges.find((e) => e.target === node.id);
        return (
          <View key={node.id}>
            {incoming ? <Connector status={incoming.status} /> : null}
            <GraphNode node={node} onPress={() => onSelect(node.id)} />
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  connector: { alignItems: 'center', height: 24 },
  line: { width: 2, flex: 1 },
  arrow: { marginTop: -5, marginBottom: -2 },
  node: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    borderWidth: 1,
    borderRadius: radius.md,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
    minHeight: 64,
  },
  nodeRunning: { borderWidth: 2 },
  nodeSkipped: { opacity: 0.65, borderStyle: 'dashed' },
  pressed: { opacity: 0.8 },
  icon: { width: 24, alignItems: 'center' },
  text: { flex: 1 },
  name: { fontSize: 15, fontWeight: '600', color: colors.text },
  meta: { fontSize: 12, fontWeight: '600', marginTop: 2 },
  error: { fontSize: 12, lineHeight: 17, color: colors.danger, marginTop: 4 },
});
