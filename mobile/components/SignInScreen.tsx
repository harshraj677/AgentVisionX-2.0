import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';

import { Button } from '@/components/Button';
import { Screen } from '@/components/Screen';
import { colors, font, spacing } from '@/constants/theme';
import { login, restoreSession, type AuthState } from '@/services/auth';

export function SignInScreen({ state }: { state: AuthState }) {
  return (
    <Screen>
      <View style={styles.center}>
        <Text style={font.body}>AgentVision X</Text>
        {state.status === 'loading' ? (
          <ActivityIndicator color={colors.textMuted} />
        ) : (
          <>
            {state.message ? (
              <Text accessibilityRole="alert" style={styles.message}>
                {state.message}
              </Text>
            ) : (
              <Text style={[font.small, styles.text]}>Sign in to continue.</Text>
            )}
            {state.status === 'error' ? (
              <Button label="Try again" onPress={() => void restoreSession()} />
            ) : (
              <Button label="Sign in" onPress={() => void login()} loading={state.busy} />
            )}
          </>
        )}
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: spacing.lg, padding: spacing.xl },
  text: { textAlign: 'center' },
  message: { color: colors.danger, textAlign: 'center', fontSize: 14 },
});
