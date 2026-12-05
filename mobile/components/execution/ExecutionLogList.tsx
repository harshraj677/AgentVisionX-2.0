import { StyleSheet, Text, View } from 'react-native';

import { colors, font, spacing } from '@/constants/theme';
import { formatTime } from '@/services/executionState';
import type { ExecutionLog } from '@/types/execution';

import { LEVEL_COLOR } from './statusStyle';

export function ExecutionLogList({ logs }: { logs: ExecutionLog[] }) {
  if (!logs.length) return <Text style={font.small}>No log entries.</Text>;
  return (
    <View>
      {logs.map((log) => (
        <View key={log.id} style={styles.row}>
          <Text style={styles.head}>
            {formatTime(log.timestamp)} <Text style={[styles.level, { color: LEVEL_COLOR[log.level] }]}>{log.level}</Text>
          </Text>
          <Text style={styles.message} selectable>
            {log.message}
          </Text>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { paddingVertical: spacing.xs, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: colors.border },
  head: { fontSize: 11, color: colors.textMuted, fontVariant: ['tabular-nums'] },
  level: { fontWeight: '700' },
  message: { fontSize: 13, lineHeight: 18, color: colors.text },
});
