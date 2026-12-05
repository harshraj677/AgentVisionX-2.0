import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { colors, font, radius, spacing } from '@/constants/theme';
import { formatDuration, formatPayload, formatTime, logsForNode, nodeAppearance } from '@/services/executionState';
import type { ExecutionNode, ExecutionSnapshot, NodeStatus } from '@/types/execution';

import { ExecutionLogList } from './ExecutionLogList';
import { TONE } from './statusStyle';

/** Why a field is empty, so nothing is ever invented for a step that has not run. */
const EMPTY: Record<NodeStatus, string> = {
  pending: 'Pending: this step has not run yet.',
  queued: 'Queued: waiting for a free slot.',
  running: 'Not available while the step is running.',
  completed: 'Nothing was recorded.',
  failed: 'The step failed before producing this.',
  skipped: 'Skipped: this step did not run.',
  cancelled: 'Cancelled before it produced this.',
};

function Row({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.row}>
      <Text style={styles.label}>{label}</Text>
      <Text style={styles.value} selectable>
        {value}
      </Text>
    </View>
  );
}

function Payload({ title, payload, status }: { title: string; payload: Record<string, unknown> | null; status: NodeStatus }) {
  return (
    <View>
      <Text style={styles.section}>{title}</Text>
      {payload ? (
        <Text style={styles.code} selectable>
          {formatPayload(payload)}
        </Text>
      ) : (
        <Text style={font.small}>{EMPTY[status]}</Text>
      )}
    </View>
  );
}

export function NodeInspector({
  snapshot,
  node,
  onClose,
}: {
  snapshot: ExecutionSnapshot;
  node: ExecutionNode | null;
  onClose: () => void;
}) {
  const insets = useSafeAreaInsets();
  const look = node ? nodeAppearance(node.status) : null;
  return (
    <Modal visible={!!node} transparent animationType="slide" onRequestClose={onClose}>
      <Pressable style={styles.backdrop} onPress={onClose} accessibilityLabel="Close step details" />
      {node && look ? (
        <View style={[styles.sheet, { paddingBottom: insets.bottom + spacing.md }]}>
          <View style={styles.handle} />
          <ScrollView contentContainerStyle={styles.body}>
            <Text style={styles.title}>{node.name}</Text>
            <Text style={font.small}>{node.description}</Text>
            <Row label="Status" value={look.label} />
            <Row label="Execution ID" value={snapshot.execution_id} />
            <Row label="Started" value={formatTime(node.started_at)} />
            <Row label="Completed" value={formatTime(node.completed_at)} />
            <Row label="Duration" value={formatDuration(node.duration_ms)} />
            {node.usage?.total_tokens != null ? (
              <Row
                label="Tokens (provider-reported)"
                value={`${node.usage.total_tokens} total · ${node.usage.input_tokens ?? '?'} in · ${node.usage.output_tokens ?? '?'} out`}
              />
            ) : null}
            {node.error ? (
              <View style={[styles.errorBox, { backgroundColor: TONE.danger.background }]} accessibilityRole="alert">
                <Text style={styles.errorCode}>{node.error.code}</Text>
                <Text style={styles.errorText} selectable>
                  {node.error.message}
                </Text>
              </View>
            ) : null}
            <Payload title="INPUT" payload={node.input} status={node.status} />
            <Payload title="OUTPUT" payload={node.output} status={node.status} />
            <Text style={styles.section}>LOGS</Text>
            <ExecutionLogList logs={logsForNode(snapshot, node.id)} />
          </ScrollView>
          <Pressable accessibilityRole="button" style={styles.close} onPress={onClose}>
            <Text style={styles.closeText}>Close</Text>
          </Pressable>
        </View>
      ) : null}
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: 'rgba(15,23,42,0.4)' },
  sheet: {
    maxHeight: '80%',
    backgroundColor: colors.surface,
    borderTopLeftRadius: radius.xl,
    borderTopRightRadius: radius.xl,
    paddingHorizontal: spacing.xl,
    paddingTop: spacing.md,
  },
  handle: { alignSelf: 'center', width: 40, height: 4, borderRadius: 2, backgroundColor: colors.border, marginBottom: spacing.md },
  body: { paddingBottom: spacing.md },
  title: { fontSize: 18, fontWeight: '600', color: colors.text, marginBottom: spacing.xs },
  row: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    paddingVertical: spacing.sm,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border,
  },
  label: { fontSize: 14, color: colors.textMuted },
  value: { fontSize: 14, fontWeight: '500', color: colors.text, flexShrink: 1, textAlign: 'right', marginLeft: spacing.lg },
  section: { ...font.label, marginTop: spacing.lg, marginBottom: spacing.xs },
  code: {
    fontSize: 12,
    lineHeight: 17,
    fontFamily: 'monospace',
    color: colors.text,
    backgroundColor: colors.surfaceMuted,
    borderRadius: radius.sm,
    padding: spacing.sm,
  },
  errorBox: { borderRadius: radius.sm, padding: spacing.md, marginTop: spacing.md },
  errorCode: { fontSize: 12, fontWeight: '700', color: colors.danger },
  errorText: { fontSize: 14, lineHeight: 19, color: colors.danger, marginTop: 2 },
  close: { marginTop: spacing.sm, minHeight: 46, borderRadius: radius.md, backgroundColor: colors.primarySoft, alignItems: 'center', justifyContent: 'center' },
  closeText: { color: colors.primary, fontWeight: '600', fontSize: 15 },
});
