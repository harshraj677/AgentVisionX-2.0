/** The only file that touches the Auth0 SDK. Authorization Code + PKCE in the system browser; the SDK's credentials
 *  manager keeps tokens encrypted on the device and renews them with the rotating refresh token. A public client: there
 *  is no client secret. Needs a development or EAS build (not Expo Go). */
import Auth0, { parseIdToken } from 'react-native-auth0';

import { AuthClientError, type AuthProviderClient, type AuthUser } from './auth';

export interface Auth0Config {
  domain: string;
  clientId: string;
  audience: string;
}

const SCOPE = 'openid profile offline_access';
const SCHEME = { customScheme: 'agentvisionx' }; // must match app.config.js and the Auth0 callback URLs
const MIN_TTL_SECONDS = 60;

function translate(e: unknown): AuthClientError {
  const error = e as { type?: unknown; code?: unknown } | null;
  const type = `${String(error?.type ?? '')} ${String(error?.code ?? '')}`;
  if (/NO_NETWORK|network/i.test(type)) return new AuthClientError('network');
  if (/cancel/i.test(type)) return new AuthClientError('cancelled');
  if (/NO_CREDENTIALS|NO_REFRESH_TOKEN|RENEW_FAILED|INVALID_CREDENTIALS|SESSION_EXPIRED/.test(type)) {
    return new AuthClientError('signed_out');
  }
  return new AuthClientError('failed');
}

function userFrom(idToken: string): AuthUser {
  const user = parseIdToken(idToken);
  return { id: user.sub, name: user.name };
}

export function createAuth0Client({ domain, clientId, audience }: Auth0Config): AuthProviderClient {
  const auth0 = new Auth0({ domain, clientId });
  const credentials = auth0.credentialsManager;
  const read = async (forceRefresh = false) => {
    try {
      return await credentials.getCredentials(SCOPE, MIN_TTL_SECONDS, {}, forceRefresh);
    } catch (e) {
      throw translate(e);
    }
  };
  return {
    async restore() {
      try {
        return userFrom((await read()).idToken);
      } catch (e) {
        if (e instanceof AuthClientError && e.kind === 'signed_out') return null;
        throw e;
      }
    },
    async login() {
      try {
        const result = await auth0.webAuth.authorize({ scope: SCOPE, audience }, SCHEME);
        await credentials.saveCredentials(result);
        return userFrom(result.idToken);
      } catch (e) {
        throw translate(e);
      }
    },
    async logout() {
      // Revoke the refresh token (best effort), end the browser session, then forget the local credentials.
      try {
        const { refreshToken } = await credentials.getCredentials();
        if (refreshToken) await auth0.auth.revoke({ refreshToken });
      } catch {
        // Offline or already invalid.
      }
      try {
        await auth0.webAuth.clearSession({}, SCHEME);
      } finally {
        await credentials.clearCredentials();
      }
    },
    getAccessToken: async (forceRefresh) => (await read(forceRefresh)).accessToken,
    clear: () => credentials.clearCredentials(),
  };
}
