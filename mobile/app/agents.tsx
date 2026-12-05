import { useState } from 'react';
import { KeyboardAvoidingView, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import { AppHeader } from '@/components/AppHeader';
import { Button } from '@/components/Button';
import { ErrorBanner } from '@/components/ErrorBanner';
import { AgentRunSummary } from '@/components/execution/AgentRunSummary';
import { ExecutionProgressCard } from '@/components/execution/ExecutionProgressCard';
import { Screen } from '@/components/Screen';
import { colors, font, radius, spacing } from '@/constants/theme';
import { useExecution } from '@/hooks/useExecution';
import { usePromptReview } from '@/hooks/usePromptReview';
import { cancelExecution } from '@/services/api';
import { runExecution } from '@/services/executionStore';
import { getRoutingPreference } from '@/services/preferences';
import { validateAgentResult } from '@/services/validate';
import type { PromptSource } from '@/types/chat';

const MAX_QUERY_CHARS = 8000; // matches MAX_MESSAGE_CHARS default on the server

function Summary({ executionId }: { executionId: string }) {
  const { snapshot } = useExecution(executionId);
  return snapshot ? <AgentRunSummary snapshot={snapshot} /> : null;
}

export default function AgentsScreen() {
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [executionId, setExecutionId] = useState<string | null>(null);

  const run = async (text: string, source: PromptSource) => {
    setLoading(true);
    setFailure(null);
    setExecutionId(null);
    try {
      const routing = await getRoutingPreference();
      await runExecution(
        { workflow: 'agents', agents: {
          query: text,
          privacy_ack: true, // the user has been through the privacy review for this exact text
          prompt_source: source,
          routing_policy: routing.policy,
          model: routing.policy === 'manual' ? routing.model : undefined,
        } },
        { validate: validateAgentResult, onStarted: setExecutionId },
      );
    } catch (e) {
      setFailure(e instanceof Error ? e.message : 'Something went wrong.');
    } finally {
      setLoading(false);
    }
  };

  const review = usePromptReview((text, source) => void run(text, source));
  const busy = review.busy || loading;

  const cancel = () => {
    if (!executionId) return;
    // The follower receives the cancelled state, which ends the run above.
    cancelExecution(executionId).catch((e) => setFailure(e instanceof Error ? e.message : 'Could not cancel.'));
  };

  return (
    <Screen>
      <AppHeader title="Agents" subtitle="Only the agents your task needs are used" />
      <KeyboardAvoidingView style={styles.flex} behavior="padding">
        <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
          <TextInput
            style={styles.input}
            value={query}
            onChangeText={setQuery}
            placeholder="Describe what you need"
            placeholderTextColor={colors.textMuted}
            multiline
            maxLength={MAX_QUERY_CHARS}
            editable={!busy}
            accessibilityLabel="Task for the agents"
          />
          <Text style={font.small}>
            Checked for sensitive data first. The AI model receives your text; if the task needs the web, a search query is sent to the search service.
          </Text>
          <View>
            {loading ? (
              <Button label="Cancel execution" variant="danger" onPress={cancel} disabled={!executionId} />
            ) : (
              <Button label="Run agents" onPress={() => review.start(query)} loading={review.busy} disabled={!query.trim()} />
            )}
          </View>
          {review.error ? <ErrorBanner message={review.error} /> : null}
          {failure ? <ErrorBanner message={failure} /> : null}
          {executionId ? (
            <>
              <ExecutionProgressCard key={executionId} executionId={executionId} />
              <Summary key={`summary-${executionId}`} executionId={executionId} />
            </>
          ) : null}
        </ScrollView>
      </KeyboardAvoidingView>
      {review.modal}
    </Screen>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  body: { padding: spacing.lg, paddingBottom: spacing.xxl, gap: spacing.sm },
  input: {
    minHeight: 120,
    maxHeight: 220,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    padding: spacing.md,
    fontSize: 16,
    color: colors.text,
    textAlignVertical: 'top',
  },
});
