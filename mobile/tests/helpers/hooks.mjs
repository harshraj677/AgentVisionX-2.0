import { statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..', '..'); // mobile/
const STUBS = {
  'react-native': 'react-native.mjs',
  '@react-native-async-storage/async-storage': 'async-storage.mjs',
  'expo-crypto': 'expo-crypto.mjs',
};

const isFile = (p) => {
  try {
    return statSync(p).isFile();
  } catch {
    return false;
  }
};
const withExtension = (base) => ['', '.ts', '.tsx', '/index.ts'].map((e) => base + e).find(isFile);

export async function resolve(specifier, context, nextResolve) {
  if (STUBS[specifier]) return { url: pathToFileURL(path.join(here, 'stubs', STUBS[specifier])).href, shortCircuit: true };
  let base;
  if (specifier.startsWith('@/')) base = path.join(root, specifier.slice(2));
  else if (specifier.startsWith('.') && context.parentURL?.startsWith('file:')) base = path.resolve(path.dirname(fileURLToPath(context.parentURL)), specifier);
  const found = base && withExtension(base);
  if (found) return { url: pathToFileURL(found).href, shortCircuit: true };
  return nextResolve(specifier, context);
}
