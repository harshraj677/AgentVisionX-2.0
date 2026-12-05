import { useLocalSearchParams } from 'expo-router';
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from 'react-native';

import { AppHeader } from '@/components/AppHeader';
import { ErrorBanner } from '@/components/ErrorBanner';
import { ExecutionLogList } from '@/components/execution/ExecutionLogList';
import { SourceList } from '@/components/execution/SourceList';
import { TONE } from '@/components/execution/statusStyle';
import { Screen } from '@/components/Screen';
import { colors, font, radius, spacing } from '@/constants/theme';
import { useExecution } from '@/hooks/useExecution';
import { agentDetail } from '@/services/agentView';
import { formatTime, nodeAppearance } from '@/services/executionState';

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <View style={styles.card}>
      <Text style={font.label}>{title}</Text>
      {children}
    </View>
  );
}

export default function AgentDetailScreen() {
  const { id, nodeId } = useLocalSearchParams<{ id: string; nodeId: string }>();
  const { snapshot, error } = useExecution(id);
  const node = snapshot?.nodes.find((n) => n.id === nodeId) ?? null;
  const look = node ? nodeAppearance(node.status) : null;
  const detail = snapshot && node ? agentDetail(snapshot, node) : null;

  return (
    <Screen>
      <AppHeader title={node?.name ?? 'Agent'} subtitle={look?.label} />
      <ScrollView contentContainerStyle={styles.body}>
        {error ? <ErrorBanner message={error.message} /> : null}
        {!node || !detail || !look ? (
          error ? null : <ActivityIndicator color={colors.primary} />
        ) : (
          <>
            <Section title="PURPOSE">
              <Text style={styles.text}>{node.description}</Text>
            </Section>
            <Section title="STATUS">
              <Text style={[styles.text, { color: TONE[look.tone].color, fontWeight: '700' }]}>{look.label}</Text>
              <Text style={font.small}>
                Started {formatTime(node.started_at)} · ended {formatTime(node.completed_at)}
              </Text>
              <Text style={font.small}>Duration: {detail.duration}</Text>
              <Text style={font.small}>Tokens: {detail.tokens}</Text>
              {detail.retries ? <Text style={font.small}>Retries: {detail.retries}</Text> : null}
            </Section>
            {node.error ? <ErrorBanner message={`${node.error.code}: ${node.error.message}`} /> : null}
            <Section title="INPUT">
              <Text style={styles.text}>{detail.inputSummary ?? 'This agent has not started.'}</Text>
              {detail.inputQuery ? (
                <Text style={font.small} numberOfLines={4}>
                  {detail.inputQuery}
                </Text>
              ) : null}
            </Section>
            <Section title="OUTPUT">
              <Text style={styles.text} selectable>
                {detail.outputSummary ?? 'No output was produced.'}
              </Text>
            </Section>
            {detail.sources.length ? (
              <Section title={`SOURCES (${detail.sources.length})`}>
                <SourceList sources={detail.sources} />
              </Section>
            ) : null}
            <Section title="LOGS">
              <ExecutionLogList logs={detail.logs} />
            </Section>
          </>
        )}
      </ScrollView>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { padding: spacing.lg, paddingBottom: spacing.xxl, gap: spacing.sm },
  card: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border, borderRadius: radius.md, padding: spacing.md, gap: spacing.xs },
  text: { fontSize: 14, lineHeight: 20, color: colors.text },
});
