// Adds the Auth0 native config (Android redirect handler) once EXPO_PUBLIC_AUTH0_DOMAIN is set. Without it the app
// builds as before, for local development against a dev_header backend. Everything else lives in app.json.
module.exports = ({ config }) => {
  const domain = process.env.EXPO_PUBLIC_AUTH0_DOMAIN;
  const release = ['preview', 'production'].includes(process.env.EAS_BUILD_PROFILE);
  // A release build that cannot sign in, or only knows a development address, is useless: fail the build instead.
  if (release) {
    const missing = ['EXPO_PUBLIC_API_URL', 'EXPO_PUBLIC_AUTH0_DOMAIN', 'EXPO_PUBLIC_AUTH0_CLIENT_ID', 'EXPO_PUBLIC_AUTH0_AUDIENCE']
      .filter((name) => !process.env[name]);
    if (missing.length) throw new Error(`Release build needs: ${missing.join(', ')}`);
    if (!process.env.EXPO_PUBLIC_API_URL.startsWith('https://')) throw new Error('EXPO_PUBLIC_API_URL must be https:// in a release build');
  }
  if (!domain) return config;
  return { ...config, plugins: [...(config.plugins ?? []), ['react-native-auth0', { domain, customScheme: 'agentvisionx' }]] };
};
