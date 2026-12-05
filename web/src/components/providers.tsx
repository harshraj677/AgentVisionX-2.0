'use client';
/** Sign-in and app-wide state. With Auth0 configured nothing renders until the user is signed in. The token is held in
 *  memory by the Auth0 SDK (not localStorage); the app is a public client with no secret. */
import { Auth0Provider, useAuth0 } from '@auth0/auth0-react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';

import { setTokenGetter } from '~/lib/api';
import { ChatProvider } from '~/lib/chat';
import { AUTH, AUTH_PARTLY_CONFIGURED } from '~/lib/config';

import { Button } from './ui';

export interface Session {
  user: { id: string; name: string; email?: string } | null;
  signOut: () => void;
}

export const SessionContext = createContext<Session>({ user: null, signOut: () => {} });
export const useSession = () => useContext(SessionContext);

function Centered({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-dvh items-center justify-center p-6">
      <div className="w-full max-w-sm rounded-lg border border-line bg-panel p-6 text-center">
        <h1 className="mb-2 text-lg font-semibold">AgentVision X</h1>
        {children}
      </div>
    </div>
  );
}

function Gate({ children }: { children: ReactNode }) {
  const { isLoading, isAuthenticated, user, error, loginWithRedirect, logout, getAccessTokenSilently } = useAuth0();
  const [ready, setReady] = useState(false);
  useEffect(() => {
    if (!isAuthenticated) return;
    setTokenGetter(async () => {
      const token = await getAccessTokenSilently();
      if (!token) throw new Error('no token');
      return token;
    });
    setReady(true);
    return () => setTokenGetter(null);
  }, [isAuthenticated, getAccessTokenSilently]);

  if (isLoading || (isAuthenticated && !ready)) return <Centered>Restoring your session…</Centered>;
  if (!isAuthenticated || !user?.sub) {
    return (
      <Centered>
        <p className="mb-4 text-muted">Sign in to see your agent executions.</p>
        {error ? <p role="alert" className="mb-3 text-bad">Sign-in failed. Try again.</p> : null}
        <Button variant="primary" onClick={() => void loginWithRedirect({ appState: { returnTo: window.location.pathname } })}>
          Sign in
        </Button>
      </Centered>
    );
  }
  const session: Session = {
    user: { id: user.sub, name: user.name ?? 'Account', email: user.email },
    signOut: () => void logout({ logoutParams: { returnTo: window.location.origin } }),
  };
  return (
    <SessionContext.Provider value={session}>
      <ChatProvider key={user.sub} userId={user.sub}>{children}</ChatProvider>
    </SessionContext.Provider>
  );
}

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: 1, staleTime: 5000 } } }));
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  if (!mounted) return <Centered>Loading…</Centered>;

  if (AUTH_PARTLY_CONFIGURED) {
    return <Centered>Sign-in is only partly configured. Set all three NEXT_PUBLIC_AUTH0_* values, or none.</Centered>;
  }
  if (!AUTH) {
    return (
      <QueryClientProvider client={client}>
        <ChatProvider userId="local">{children}</ChatProvider>
      </QueryClientProvider>
    );
  }
  return (
    <Auth0Provider
      domain={AUTH.domain}
      clientId={AUTH.clientId}
      authorizationParams={{ redirect_uri: window.location.origin, audience: AUTH.audience, scope: 'openid profile email offline_access' }}
      useRefreshTokens
      useRefreshTokensFallback
      cacheLocation="memory"
      onRedirectCallback={(state) => window.history.replaceState({}, '', state?.returnTo ?? '/')}>
      <QueryClientProvider client={client}>
        <Gate>{children}</Gate>
      </QueryClientProvider>
    </Auth0Provider>
  );
}
