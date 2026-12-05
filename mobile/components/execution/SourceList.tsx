import { Alert, Linking, Pressable, StyleSheet, Text, View } from 'react-native';

import { colors, font, radius, spacing } from '@/constants/theme';
import type { AgentSource } from '@/types/agents';

/** Opens only http(s) links from the server's validated source list, after the user confirms. */
function openSource(source: AgentSource) {
  if (!/^https?:\/\//i.test(source.url)) return;
  Alert.alert('Open external link?', `${source.domain}\n\nThis opens your browser. The page has not been checked by AgentVision X.`, [
    { text: 'Cancel', style: 'cancel' },
    { text: 'Open', onPress: () => void Linking.openURL(source.url).catch(() => Alert.alert('Could not open the link.')) },
  ]);
}

export function SourceList({ sources }: { sources: AgentSource[] }) {
  return (
    <View style={styles.list}>
      {sources.map((s) => (
        <Pressable key={s.id} accessibilityRole="link" accessibilityLabel={`Source ${s.id}: ${s.title}`} onPress={() => openSource(s)} style={styles.source}>
          <Text style={styles.title} numberOfLines={2}>
            [{s.id}] {s.title}
          </Text>
          <Text style={font.small}>
            {s.domain}
            {s.cited === false ? ' · not cited' : ''}
          </Text>
          {s.flags.includes('possible_prompt_injection') ? (
            <Text style={[font.small, { color: colors.warning }]}>Instruction-like text was removed from this source.</Text>
          ) : null}
        </Pressable>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  list: { gap: spacing.xs },
  source: { borderWidth: 1, borderColor: colors.border, borderRadius: radius.sm, padding: spacing.sm, backgroundColor: colors.surface },
  title: { fontSize: 14, fontWeight: '600', color: colors.text },
});
