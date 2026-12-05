import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useState, useSyncExternalStore } from 'react';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { SignInScreen } from '@/components/SignInScreen';
import { colors } from '@/constants/theme';
import { ConversationsProvider } from '@/hooks/ConversationsContext';
import { getAuthState, subscribeAuth } from '@/services/auth';
import { setupAuth } from '@/services/authSetup';
import { initApiUrl } from '@/services/config';
import { setStorageOwner } from '@/services/storage';

export default function RootLayout() {
  const [ready, setReady] = useState(false);

  const auth = useSyncExternalStore(subscribeAuth, getAuthState, getAuthState);

  useEffect(() => {
    initApiUrl()
      .then(setupAuth)
      .finally(() => setReady(true));
  }, []);

  // Sign-in screens show while a session is being restored, so only the URL load blocks rendering.
  if (!ready && auth.status !== 'loading') return null;

  const open = auth.status === 'disabled' || auth.status === 'signed_in';
  // Set before the provider below mounts and loads history.
  if (open) setStorageOwner(auth.user?.id ?? null);

  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <StatusBar style="dark" />
        {open ? (
          <ConversationsProvider key={auth.user?.id ?? 'local'}>
            <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.background } }} />
          </ConversationsProvider>
        ) : (
          <SignInScreen state={auth} />
        )}
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}
