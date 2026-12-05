import path from 'node:path';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

const here = (p: string) => path.resolve(__dirname, p);

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: [
      { find: /^~\//, replacement: here('src') + '/' },
      { find: /^@\/services\/api$/, replacement: here('src/lib/api-error.ts') },
      { find: /^@\//, replacement: here('../mobile') + '/' },
    ],
  },
  server: { fs: { allow: [here('..')] } },
  test: { environment: 'jsdom', include: ['tests/**/*.test.{ts,tsx}'] },
});
