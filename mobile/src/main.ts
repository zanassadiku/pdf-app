import { CapacitorHttp } from '@capacitor/core';
import { Preferences } from '@capacitor/preferences';
import { createLauncher } from './launcher';

/** Set by build.mjs from CONVERTLY_SERVER (empty when not given: the app asks for the address). */
declare const __DEFAULT_SERVER__: string;

/** The one and only thing the app stores. */
const KEY = 'server_url';

const root = document.getElementById('app');
if (root) {
  const launcher = createLauncher({
    root,
    defaultServer: __DEFAULT_SERVER__,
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
