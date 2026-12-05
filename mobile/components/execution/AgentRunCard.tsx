import { Ionicons } from '@expo/vector-icons';
import { useRouter } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';

import { colors, font, radius, spacing } from '@/constants/theme';
import { useExecution } from '@/hooks/useExecution';
import { cancelExecution } from '@/services/api';
import { formatDuration, nodeAppearance } from '@/services/executionState';
import { runHeadline, runRecord, usageLine, type RunRecord, type RunStep } from '@/services/runRecord';

import { SourceList } from './SourceList';
import { TONE } from './statusStyle';

function Step({ step }: { step: RunStep }) {
  const look = nodeAppearance(step.status);
  const tone = TONE[look.tone];
  return (
    <View style={styles.step}>
      {look.icon ? <Ionicons name={look.icon} size={16} color={tone.color} /> : <ActivityIndicator size="small" color={tone.color} />}
      <View style={styles.flex}>
        <View style={styles.stepTop}>
          <Text style={styles.stepName}>{step.name}</Text>
          <Text style={[font.small, { color: tone.color }]}>
            {look.label}
            {step.durationMs != null ? ` · ${formatDuration(step.durationMs)}` : ''}
          </Text>
        </View>
        {step.status === 'completed' || step.status === 'failed' ? (
          <Text style={font.small}>
            {step.agentId === 'search' ? 'Web search (no model tokens)' : usageLine(step.usage)}
            {step.unreported ? ` · ${step.unreported} call(s) without usage` : ''}
          </Text>
        ) : null}
        {step.retries ? <Text style={[font.small, { color: colors.warning }]}>Retried {step.retries} time(s)</Text> : null}
        {step.error ? <Text style={[font.small, { color: colors.danger }]}>{step.error}</Text> : null}
      </View>
    </View>
  );
}

export function AgentRunCard({ run, executionId, onCancel }: { run: RunRecord; executionId?: string; onCancel?: () => void }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const running = run.status === 'running' || run.status === 'pending';
  return (
    <View style={styles.card}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: open }}
        accessibilityLabel={`${runHeadline(run)}. ${open ? 'Hide' : 'Show'} agent details`}
        accessibilityLiveRegion={running ? 'polite' : 'none'}
        style={styles.header}
        onPress={() => setOpen((v) => !v)}>
        {running ? <ActivityIndicator size="small" color={colors.primary} /> : <Ionicons name="people-outline" size={18} color={colors.primary} />}
        <View style={styles.flex}>
          <Text style={styles.headline}>{runHeadline(run)}</Text>
          <Text style={font.small}>
            {[run.category, run.selected.join(' → '), run.durationMs != null ? formatDuration(run.durationMs) : null]
              .filter(Boolean)
              .join(' · ')}
          </Text>
        </View>
        <Ionicons name={open ? 'chevron-up' : 'chevron-down'} size={18} color={colors.textMuted} />
      </Pressable>
      {open || running ? (
        <View style={styles.body}>
          {run.steps.map((s) => (
            <Step key={s.nodeId} step={s} />
          ))}
        </View>
      ) : null}
      {open ? (
        <View style={styles.body}>
          {run.status === 'completed' ? (
            <>
              <Text style={font.small}>Run total: {usageLine(run.usage)}</Text>
              {run.unreported ? <Text style={font.small}>{run.unreported} model call(s) reported no usage.</Text> : null}
              <Text style={[font.small, { color: run.qualityOk ? colors.success : colors.warning }]}>
                Quality: {run.quality}
                {run.revisions ? ` · ${run.revisions} revision(s)` : ''}
              </Text>
            </>
          ) : null}
          {run.usedFallbackRouting ? <Text style={font.small}>Agents were chosen by local fallback rules.</Text> : null}
          {run.failedAgents.length ? (
            <Text style={[font.small, { color: colors.warning }]}>Completed without: {run.failedAgents.join(', ')}</Text>
          ) : null}
          {run.error ? <Text style={[font.small, { color: colors.danger }]}>{run.error}</Text> : null}
          {run.sources.length ? (
            <>
              <Text style={font.label}>SOURCES</Text>
              <SourceList sources={run.sources} />
            </>
          ) : null}
          {executionId ? (
            <Pressable
              accessibilityRole="button"
              hitSlop={8}
              onPress={() => router.push({ pathname: '/execution/[id]', params: { id: executionId } })}>
              <Text style={styles.link}>View execution graph</Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}
      {running && onCancel ? (
        <Pressable accessibilityRole="button" accessibilityLabel="Cancel this request" hitSlop={8} onPress={onCancel}>
          <Text style={[styles.link, { color: colors.danger }]}>Cancel</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

/** The run in progress (or just failed), following the same server connection as the graph screen. */
export function LiveAgentRun({ executionId }: { executionId: string }) {
  const { snapshot, error, connection } = useExecution(executionId);
  const [cancelFailed, setCancelFailed] = useState(false);
  if (!snapshot) {
    return <Text style={font.small}>{error ? 'Progress is no longer available.' : 'Starting…'}</Text>;
  }
  const cancel = () => {
    setCancelFailed(false);
    cancelExecution(executionId).catch(() => setCancelFailed(true));
  };
  return (
    <View>
      <AgentRunCard run={runRecord(snapshot)} executionId={executionId} onCancel={cancel} />
      {connection === 'offline' ? <Text style={font.small}>Connection lost · retrying</Text> : null}
      {cancelFailed ? <Text style={[font.small, { color: colors.danger }]}>Could not cancel. Try again.</Text> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  card: {
    alignSelf: 'stretch',
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    padding: spacing.md,
    marginVertical: spacing.xs,
    gap: spacing.sm,
  },
  header: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  headline: { fontSize: 14, fontWeight: '600', color: colors.text },
  body: { gap: spacing.sm, borderTopWidth: 1, borderTopColor: colors.border, paddingTop: spacing.sm },
  step: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.sm },
  stepTop: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.sm },
  stepName: { fontSize: 14, color: colors.text, flexShrink: 1 },
  link: { fontSize: 13, fontWeight: '600', color: colors.primary },
});
