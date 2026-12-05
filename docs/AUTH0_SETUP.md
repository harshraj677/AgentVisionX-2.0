# Auth0 setup (do this in the dashboard)

The app code is in place (Authorization Code + PKCE, `mobile/services/auth0Client.ts`). Only the Auth0 account side is left. Nothing here is a password you should share; the **Client Secret is never used**.

1. Sign up at auth0.com and create a tenant. Note the **Domain** (like `dev-xxxx.us.auth0.com`).
2. **Applications > APIs > Create API.** Name `AgentVision X API`, Identifier `https://api.agentvisionx` (a label; nothing calls it), algorithm **RS256**. Then in its **Settings** turn on **Allow Offline Access** and save.
3. **Applications > Applications > Create Application > Native**, name `AgentVision X Mobile`. Note the **Client ID**.
4. In that application's **Settings**:
   * Allowed Callback URLs: `agentvisionx://YOUR_DOMAIN/android/com.harshraj.agentvisionx/callback`
   * Allowed Logout URLs: the same value
   * Refresh Token Rotation: **on**; set an absolute expiry
   * Advanced Settings > Grant Types: **Authorization Code** and **Refresh Token** only
   * Save.
5. If the API has an **Application Access** (or **Machine to Machine / APIs**) tab, allow this application **user access** to `AgentVision X API`.
6. **Close public sign-up**, or anyone can spend your Gemini and Tavily quota:
   * **Authentication > Database > Username-Password-Authentication**: turn on **Disable Sign Ups**.
   * In that connection's **Applications** tab, enable the mobile application.
   * **Authentication > Social**: turn off every social connection for this application (Google is often on by default).
7. **User Management > Users > Create User**: make your own user (and a second one to test that accounts are separated).

## Values to give the project

| Value | Server (`deploy/.env.production`) | App build (`mobile/.env` or EAS environment) |
|---|---|---|
| Domain | `AUTH_ISSUER=https://YOUR_DOMAIN/` (keep the trailing slash) | `EXPO_PUBLIC_AUTH0_DOMAIN=YOUR_DOMAIN` |
| API Identifier | `AUTH_AUDIENCE=...` | `EXPO_PUBLIC_AUTH0_AUDIENCE=...` |
| Client ID | not needed | `EXPO_PUBLIC_AUTH0_CLIENT_ID=...` |

These three are public identifiers and safe to paste in chat.

Sign-in needs an EAS or development build; it does not work in Expo Go. Custom-scheme callbacks are acceptable for this demo; move to Android App Links before a store release.
