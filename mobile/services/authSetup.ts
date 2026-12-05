/** Turns sign-in on from the public build configuration. Call once, before the first request. */
import { configureAuth, failAuthSetup, restoreSession } from './auth';

export async function setupAuth(): Promise<void> {
  // Read literally: Expo inlines EXPO_PUBLIC_* only for direct property access.
  const domain = process.env.EXPO_PUBLIC_AUTH0_DOMAIN;
  const clientId = process.env.EXPO_PUBLIC_AUTH0_CLIENT_ID;
  const audience = process.env.EXPO_PUBLIC_AUTH0_AUDIENCE;
  if (!domain && !clientId && !audience) return; // local development: no sign-in
  if (!domain || !clientId || !audience) {
    failAuthSetup('Sign-in is only partly configured in this build. Set all three EXPO_PUBLIC_AUTH0_* values.');
    return;
  }
  try {
    // Loaded only when configured: the native module does not exist in Expo Go.
    const { createAuth0Client } = require('./auth0Client') as typeof import('./auth0Client');
    configureAuth(createAuth0Client({ domain, clientId, audience }));
  } catch {
    failAuthSetup('Sign-in needs a development or release build of the app (it does not work in Expo Go).');
    return;
  }
  await restoreSession();
}
