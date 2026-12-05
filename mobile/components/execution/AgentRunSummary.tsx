import { StyleSheet, Text, View } from 'react-native';

import { colors, font, radius, spacing } from '@/constants/theme';
import { runSummary } from '@/services/agentView';
import type { ExecutionSnapshot } from '@/types/execution';

import { SourceList } from './SourceList';

function Field({ label, value }: { label: string; value: string }) {
  return (
    <View>
      <Text style={font.label}>{label}</Text>
      <Text style={styles.value} selectable>
        {value}
      </Text>
    </View>
  );
}

/** Execution summary of a multi-agent run. */
export function AgentRunSummary({ snapshot }: { snapshot: ExecutionSnapshot }) {
  const s = runSummary(snapshot);
  return (
    <View style={styles.card}>
      {s.query ? <Field label="QUERY" value={s.query} /> : null}
      <Field label="SELECTED AGENTS" value={s.selected ?? 'Not decided yet'} />
      {s.routingReason ? <Text style={font.small}>{s.routingReason}</Text> : null}
      {s.usedFallbackRouting ? (
        <Text style={[font.small, { color: colors.warning }]}>The routing model failed, so local fallback rules chose the agents.</Text>
      ) : null}
      <Field label="STATUS" value={`${s.status}${s.duration ? ` · ${s.duration}` : ''}`} />

      {s.response != null ? (
        <>
          <Text style={font.label}>FINAL RESPONSE</Text>
          <Text style={styles.response} selectable>
            {s.response}
          </Text>
          <Text style={[styles.quality, s.qualityOk ? styles.good : styles.bad]}>
            {s.quality}
            {s.revisions ? ` · ${s.revisions} revision${s.revisions === 1 ? '' : 's'}` : ''}
          </Text>
          {!s.qualityOk
            ? s.qualityNotes.map((note, i) => (
                <Text key={i} style={font.small}>
                  • {note}
                </Text>
              ))
            : null}
          {s.degraded ? <Text style={[font.small, { color: colors.warning }]}>{s.degraded}</Text> : null}
          <Field label="TOTAL TOKENS" value={s.tokens ?? 'Not available'} />
          {s.models.length ? <Field label="MODELS" value={s.models.join(', ')} /> : null}
          {s.sources.length ? (
            <>
              <Text style={font.label}>SOURCES ({s.sources.length})</Text>
              <SourceList sources={s.sources} />
            </>
          ) : null}
        </>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border, borderRadius: radius.md, padding: spacing.md, gap: spacing.sm, marginTop: spacing.sm },
  value: { fontSize: 14, lineHeight: 20, color: colors.text },
  response: { fontSize: 16, lineHeight: 24, color: colors.text },
  quality: { fontSize: 13, fontWeight: '600', padding: spacing.sm, borderRadius: radius.sm },
  good: { backgroundColor: colors.successSoft, color: colors.success },
  bad: { backgroundColor: colors.warningSoft, color: colors.warning },
});
