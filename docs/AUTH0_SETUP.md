# Auth0 Development Tenant: Setup Checklist (Phase 4.2a)

**Status: nothing here has been done.** No tenant, application or API exists yet, nothing is installed, and no code uses Auth0. You (the owner) perform every step in the Auth0 dashboard yourself. Never paste a secret, token or password into chat, an issue, a screenshot or a committed file. The design this follows: [AUTH_ARCHITECTURE.md](AUTH_ARCHITECTURE.md).

## Placeholders used below

| Placeholder | Meaning | Secret? | Where it will live |
|---|---|---|---|
| `<AUTH0_DOMAIN>` | Tenant domain, e.g. `dev-xxxx.<region>.auth0.com` | No | `backend/.env` (`AUTH_ISSUER`) and the mobile app config |
| `<API_AUDIENCE>` | The Identifier of the Auth0 **API** you create (a URI-like string you choose, e.g. `https://api.agentvision.local`; it is never called) | No | `backend/.env` (`AUTH_AUDIENCE`) and the mobile app config |
| `<MOBILE_CLIENT_ID>` | Client ID of the Auth0 **Native** application | No (public client, PKCE, no client secret) | mobile app config only |
| `<ANDROID_PACKAGE>` | Permanent, all-lowercase Android package name (decision pending) | No | `mobile/app.json` (`android.package`) |
| `<CUSTOM_SCHEME>` | URL scheme; the app already uses `agentvisionx` | No | `mobile/app.json` (`scheme`) and the SDK config plugin |
| `<CALLBACK_URI>` | `<CUSTOM_SCHEME>://<AUTH0_DOMAIN>/android/<ANDROID_PACKAGE>/callback` | No | Auth0 dashboard (Allowed Callback URLs) |
| `<LOGOUT_URI>` | the same value as `<CALLBACK_URI>` | No | Auth0 dashboard (Allowed Logout URLs) |

The Native application's **client secret is not used** and must never be copied into the app, `.env.example`, logs or documentation. The backend validates tokens with the tenant's public signing keys and needs no Auth0 secret.

Callback format source: the `react-native-auth0` README ("Expo with a customScheme": scheme is the custom value, the path still uses the package name; case-sensitive; package name all lowercase; **no trailing slash**). Re-check it against the SDK version actually installed.

## Steps (owner, in the Auth0 dashboard)

1. Create a **development** tenant (not production). Note `<AUTH0_DOMAIN>`.
2. **Applications → APIs → Create API.** Name: `AgentVision X API (dev)`. Identifier: `<API_AUDIENCE>`. Signing algorithm: **RS256**. In its settings enable **Allow Offline Access** (needed for refresh tokens). Leave token lifetimes at the defaults for now and note them (a short access-token lifetime limits revocation delay).
3. **Applications → Create Application → Native.** Name: `AgentVision X Mobile (dev)`. Note `<MOBILE_CLIENT_ID>`.
4. In that application's settings:
   - Allowed Callback URLs: `<CALLBACK_URI>`
   - Allowed Logout URLs: `<LOGOUT_URI>`
   - Leave Allowed Web Origins and Allowed Origins (CORS) empty (no web client).
   - Refresh Token Rotation: **enabled**; Refresh Token Expiration: absolute expiration enabled (choose a lifetime and note it).
   - Grant types: keep Authorization Code and Refresh Token; disable Implicit and Password if shown.
5. **Authentication → Database** (or a social connection): enable one connection for this application and create **two synthetic test users** (for cross-user tests on the phone). Use throwaway addresses you control; record the passwords only in your own password manager.
6. Optional but recommended: enable MFA for the tenant's dashboard admins (your own account).

## What will be configured in the repository later (after approval, in Phase 4.2b / 4.3)

Backend (`backend/.env`, edited by you; `backend/.env.example` gets **names only**):

```
ENVIRONMENT=development              # NEW setting (proposed; none exists today). dev_header is refused unless this is development
AUTH_MODE=oidc                       # or dev_header (today's X-Document-Scope behaviour), development only
AUTH_ISSUER=https://<AUTH0_DOMAIN>/  # note the trailing slash Auth0 puts in the iss claim
AUTH_AUDIENCE=<API_AUDIENCE>
```

Mobile (`mobile/app.json` / app config; none of these values is secret, all are bundled into the app):

```
android.package: <ANDROID_PACKAGE>
scheme: <CUSTOM_SCHEME>
plugins: [["react-native-auth0", { "domain": "<AUTH0_DOMAIN>", "customScheme": "<CUSTOM_SCHEME>" }]]
EXPO_PUBLIC_AUTH0_DOMAIN / EXPO_PUBLIC_AUTH0_CLIENT_ID / EXPO_PUBLIC_AUTH0_AUDIENCE   (names proposed; public values)
```

## Not covered here

Android App Links (`https://` callbacks; needed before any release, requires the signing-certificate SHA-256), production tenants, custom domains, social-login configuration, account deletion at the provider. All are later phases.
