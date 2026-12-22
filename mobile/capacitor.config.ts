import type { CapacitorConfig } from '@capacitor/cli';
import { ALLOWED_HOST_PATTERNS } from './src/allowed';

// Pure data: importable from tests without side effects.
const config: CapacitorConfig = {
  appId: 'systems.digitalflow.convertly',
  appName: 'Convertly',
  webDir: 'www',
  server: {
    androidScheme: 'https',
    cleartext: false,
    // The WebView may only leave the bundled launcher for these hosts (same list the launcher validates).
    allowNavigation: [...ALLOWED_HOST_PATTERNS],
  },
  plugins: {
    CapacitorHttp: { enabled: true },
    SplashScreen: { launchShowDuration: 600, backgroundColor: '#0B0F14' },
  },
  android: {
    allowMixedContent: false,
    webContentsDebuggingEnabled: false,
    appendUserAgent: 'ConvertlyApp',
  },
};

export default config;
