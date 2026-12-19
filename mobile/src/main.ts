import { CapacitorHttp } from '@capacitor/core';
import { Preferences } from '@capacitor/preferences';
import { createLauncher } from './launcher';

/** The one and only thing the app stores. */
const KEY = 'server_url';

const root = document.getElementById('app');
if (root) {
  const launcher = createLauncher({
    root,
    prefs: {
      get: async () => (await Preferences.get({ key: KEY })).value,
      set: value => Preferences.set({ key: KEY, value }),
      clear: () => Preferences.remove({ key: KEY }),
    },
    // Native request: not subject to the page's CSP connect-src or to CORS.
    http: {
      get: async (url, timeoutMs) => {
        const r = await CapacitorHttp.get({
          url,
          headers: { Accept: 'application/json' },
          connectTimeout: timeoutMs,
          readTimeout: timeoutMs,
        });
        return { status: r.status, body: r.data as unknown };
      },
    },
    // replace(): the launcher is not kept in history, so Back from the app exits instead of reopening it.
    go: url => { window.location.replace(url); },
  });
  void launcher.start();
}
