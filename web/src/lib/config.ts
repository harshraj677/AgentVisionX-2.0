/** Build-time public configuration. The backend address is fixed here on purpose: the sign-in token is only ever sent
 *  to it, and nothing in the running app can point it somewhere else. */
export const API_URL = (process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000').replace(/\/+$/, '');

const domain = process.env.NEXT_PUBLIC_AUTH0_DOMAIN;
const clientId = process.env.NEXT_PUBLIC_AUTH0_CLIENT_ID;
const audience = process.env.NEXT_PUBLIC_AUTH0_AUDIENCE;

export const AUTH =
  domain && clientId && audience ? { domain, clientId, audience } : null;
export const AUTH_PARTLY_CONFIGURED = !AUTH && Boolean(domain || clientId || audience);
