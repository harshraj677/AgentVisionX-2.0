import type { Metadata } from 'next';
import type { ReactNode } from 'react';

import { Providers } from '~/components/providers';
import { Shell } from '~/components/shell';

import './globals.css';

export const metadata: Metadata = { title: 'AgentVision X', description: 'AI agent observability and orchestration' };

// Applies the saved theme before the first paint, so there is no flash of the wrong one.
const THEME = `try{var t=localStorage.getItem('agentvision.theme');if(t==='dark'||(t==='system'&&matchMedia('(prefers-color-scheme: dark)').matches))document.documentElement.classList.add('dark')}catch(e){}`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME }} />
      </head>
      <body>
        <Providers>
          <Shell>{children}</Shell>
        </Providers>
      </body>
    </html>
  );
}
