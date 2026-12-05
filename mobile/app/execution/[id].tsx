import { useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';

import { AgentRunSummary } from '@/components/execution/AgentRunSummary';
import { AppHeader } from '@/components/AppHeader';
import { Button } from '@/components/Button';
import { ErrorBanner } from '@/components/ErrorBanner';
import { ExecutionGraph } from '@/components/execution/ExecutionGraph';
import { ExecutionLogList } from '@/components/execution/ExecutionLogList';
import { NodeInspector } from '@/components/execution/NodeInspector';
import { Screen } from '@/components/Screen';
import { colors, font, radius, spacing } from '@/constants/theme';
import { useExecution } from '@/hooks/useExecution';
import { cancelExecution } from '@/services/api';
import type { Connection } from '@/services/executionFollower';
import { formatDuration, formatTime, isFinished, progressOf, summaryOf } from '@/services/executionState';

const CONNECTION_TEXT: Record<Connection, string> = {
  connecting: 'Connecting…',
  live: 'Live updates',
  polling: 'Live connection unavailable · checking periodically',
  offline: 'Cannot reach the backend · retrying. The graph shows the last known state.',
  closed: '',
};

const WORKFLOW_TITLE = { chat: 'Chat', research: 'Research', agents: 'Multi-agent' } as const;

export default function ExecutionScreen() {
  const router = useRouter();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { snapshot, connection, error, reload } = useExecution(id);
  const [selected, setSelected] = useState<string | null>(null);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const node = snapshot?.nodes.find((n) => n.id === selected) ?? null;
  const progress = snapshot ? progressOf(snapshot) : null;
  const stale = !!snapshot && !isFinished(snapshot) && (connection === 'offline' || !!error);

  return (
    <Screen>
      <AppHeader
        title="Execution graph"
        subtitle={snapshot ? `${WORKFLOW_TITLE[snapshot.workflow]} workflow` : undefined}
      />
      <ScrollView contentContainerStyle={styles.body}>
        {error ? (
          <>
            <ErrorBanner message={error.message} />
            {error.code !== 'execution_not_found' ? <Button label="Check again" onPress={reload} /> : null}
          </>
        ) : null}

        {!snapshot ? (
          error ? null : (
            <View style={styles.loading}>
              <ActivityIndicator color={colors.primary} />
              <Text style={font.small}>
                {connection === 'offline' ? CONNECTION_TEXT.offline : 'Loading the execution…'}
              </Text>
            </View>
          )
        ) : (
          <>
            <View style={styles.summary} accessibilityLiveRegion="polite">
              <Text style={[styles.status, snapshot.status === 'failed' && { color: colors.danger }, snapshot.status === 'completed' && { color: colors.success }]}>
                {summaryOf(snapshot)}
              </Text>
              {progress ? (
                <View style={styles.track}>
                  <View
                    style={[
                      styles.fill,
                      { width: `${(100 * progress.completed) / progress.total}%` },
                      snapshot.status === 'failed' && { backgroundColor: colors.danger },
                    ]}
                  />
                </View>
              ) : null}
              <Text style={font.small}>
                Started {formatTime(snapshot.started_at)}
                {snapshot.completed_at ? ` · ended ${formatTime(snapshot.completed_at)} · ${formatDuration(snapshot.duration_ms)}` : ''}
              </Text>
              {snapshot.usage?.total_tokens != null ? (
                <Text style={font.small}>{snapshot.usage.total_tokens} tokens (provider-reported)</Text>
              ) : null}
              <Text style={styles.id} selectable>
                {snapshot.execution_id}
              </Text>
              {snapshot.query ? (
                <Text style={styles.query} numberOfLines={3}>
                  {snapshot.query}
                </Text>
              ) : (
                <Text style={font.small}>The query is shown only after it passes the privacy check.</Text>
              )}
              {!isFinished(snapshot) && CONNECTION_TEXT[connection] ? (
                <Text style={[font.small, stale && { color: colors.warning }]}>{CONNECTION_TEXT[connection]}</Text>
              ) : null}
            </View>

            {snapshot.error ? <ErrorBanner message={snapshot.error.message} /> : null}
            {cancelError ? <ErrorBanner message={cancelError} /> : null}
            {snapshot.workflow === 'agents' && !isFinished(snapshot) ? (
              <Button
                label="Cancel execution"
                variant="danger"
                onPress={() => {
                  setCancelError(null);
                  // The live updates (or the next poll) deliver the cancelled state.
                  cancelExecution(id).catch((e) => setCancelError(e instanceof Error ? e.message : 'Could not cancel.'));
                }}
              />
            ) : null}

            <ExecutionGraph
              snapshot={snapshot}
              onSelect={(nodeId) => {
                // Agents get a full screen; the other steps keep the sheet.
                if (snapshot.nodes.find((n) => n.id === nodeId)?.agent_id) {
                  router.push({ pathname: '/agent-detail', params: { id, nodeId } });
                } else setSelected(nodeId);
              }}
            />
            <Text style={[font.small, styles.hint]}>Tap a step to see its details.</Text>

            {snapshot.workflow === 'agents' ? <AgentRunSummary snapshot={snapshot} /> : null}

            {snapshot.unavailable_stages.length ? (
              <View style={styles.card}>
                <Text style={font.label}>NOT PART OF THIS WORKFLOW</Text>
                {snapshot.unavailable_stages.map((s) => (
                  <Text key={s.name} style={styles.unavailable}>
                    <Text style={styles.unavailableName}>{s.name}: </Text>
                    {s.reason}
                  </Text>
                ))}
              </View>
            ) : null}

            <View style={styles.card}>
              <Text style={[font.label, styles.logsLabel]}>EXECUTION LOGS ({snapshot.logs.length})</Text>
              <ExecutionLogList logs={snapshot.logs} />
            </View>
          </>
        )}
      </ScrollView>
      {snapshot ? <NodeInspector snapshot={snapshot} node={node} onClose={() => setSelected(null)} /> : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { padding: spacing.lg, paddingBottom: spacing.xxl, gap: spacing.sm },
  loading: { alignItems: 'center', gap: spacing.sm, padding: spacing.xl },
  summary: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border, borderRadius: radius.md, padding: spacing.lg, gap: 6, marginBottom: spacing.sm },
  status: { fontSize: 16, fontWeight: '700', color: colors.text },
  track: { height: 6, borderRadius: 3, backgroundColor: colors.border, overflow: 'hidden' },
  fill: { height: 6, backgroundColor: colors.success },
  id: { fontSize: 11, color: colors.textMuted, fontFamily: 'monospace' },
  query: { fontSize: 14, lineHeight: 20, color: colors.text },
  hint: { textAlign: 'center' },
  card: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border, borderRadius: radius.md, padding: spacing.md, gap: spacing.xs, marginTop: spacing.sm },
  unavailable: { fontSize: 13, lineHeight: 18, color: colors.textMuted },
  unavailableName: { fontWeight: '700' },
  logsLabel: { marginBottom: spacing.xs },
});
