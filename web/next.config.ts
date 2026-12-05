import path from 'node:path';
import type { NextConfig } from 'next';

// The page may talk to this app, the one configured backend and (when set) the Auth0 tenant. Next's own inline
// bootstrap scripts need 'unsafe-inline' without a per-request nonce; development also needs eval and the reload socket.
const dev = process.env.NODE_ENV !== 'production';
const api = new URL(process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000').origin;
const auth0 = process.env.NEXT_PUBLIC_AUTH0_DOMAIN ? ` https://${process.env.NEXT_PUBLIC_AUTH0_DOMAIN}` : '';
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ''}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "font-src 'self'",
  `connect-src 'self' ${api} ${api.replace(/^http/, 'ws')}${auth0}${dev ? ' ws:' : ''}`,
  `frame-src${auth0 || " 'none'"}`,
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join('; ');

const config: NextConfig = {
  // The repository root, so the shared files in ../mobile can be compiled.
  turbopack: { root: path.join(__dirname, '..') },
  outputFileTracingRoot: path.join(__dirname, '..'),
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: '/:path*',
        headers: [
          { key: 'Content-Security-Policy', value: csp },
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'X-Frame-Options', value: 'DENY' },
          { key: 'Referrer-Policy', value: 'no-referrer' },
        ],
      },
    ];
  },
};

export default config;
