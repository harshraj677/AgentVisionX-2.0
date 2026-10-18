// Loaded with `node --import` (see the npm "test" script). Lets the tests import the app's real TypeScript services in
// plain Node: it maps the "@/" alias, resolves extensionless imports, and replaces ONLY the native modules with stubs.
import { register } from 'node:module';

register('./hooks.mjs', import.meta.url);
