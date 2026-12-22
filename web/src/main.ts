import { fetchFormats, fetchJob, uploadJob, watchJob } from './api';
import { createController } from './controller';
import { createStore } from './state';
import { applyTheme, currentTheme, nextTheme, toggleLabel } from './theme';
import { dropClick, pickFiles } from './pick';
import { createView } from './ui';
import { createAppView } from './appview';
import { createRouter } from './router';
import { fetchTools, uploadTool } from './toolsApi';
import { initHeader } from './header';
import { ANON_ME, deleteAccount, deleteJob, fetchHistory, fetchMe, login, logout, signup, updateName } from './auth';
import { renderAccountControl } from './authHeader';
import { trackDepth, wireBack } from './backLink';
import { fetchStats } from './stats';
import { fetchQuota } from './quota';
import type { FormatsResponse } from './types';

const store = createStore();
const ctl = createController(store, { fetchFormats, uploadJob, watchJob });
const view = createView(document, {
  onTarget: ctl.chooseTarget,
  onOption: ctl.setOption,
  onConvert: ctl.convert,
  onBack: ctl.back,
  onRetry: ctl.retry,
  onReset: ctl.reset,
  onReload: () => void ctl.load(),
});
store.subscribe((s, prev) => view.render(s, prev));
view.render(store.get());

const $ = (id: string) => document.getElementById(id)!;
const drop = $('drop');
const input = $('file') as HTMLInputElement;
const browse = $('browse');
const noteEl = $('drop-note');
const say = (message: string) => { noteEl.textContent = message; };

// Choose a file: button, drag-and-drop, or paste.
browse.addEventListener('click', () => input.click());
input.addEventListener('change', () => {
  pickFiles(input.files, ctl.chooseFile, say);
  input.value = ''; // allow choosing the same file again
});
drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
drop.addEventListener('dragleave', () => drop.classList.remove('over'));
drop.addEventListener('drop', e => {
  e.preventDefault();
  drop.classList.remove('over');
  pickFiles(e.dataTransfer?.files, ctl.chooseFile, say);
});
drop.addEventListener('click', e => dropClick(e, (browse as HTMLButtonElement).disabled, () => input.click()));
// A file dropped outside the drop area must not navigate the browser away.
window.addEventListener('dragover', e => e.preventDefault());
window.addEventListener('drop', e => e.preventDefault());
document.addEventListener('paste', e => {
  if (router?.current().name !== 'convert') return;
  pickFiles(e.clipboardData?.files, ctl.chooseFile, say);
});

// Theme toggle (the choice is remembered; without one the device setting applies).
const themeButton = $('theme');
const syncThemeButton = () => { themeButton.textContent = toggleLabel(currentTheme(document, window)); };
themeButton.addEventListener('click', () => {
  const swap = () => {
    applyTheme(document, nextTheme(currentTheme(document, window)));
    syncThemeButton();
  };
  // Where supported, reveal the new theme as a circle growing from the toggle (CSS draws it; reduced motion skips it).
  const vt = (document as Document & { startViewTransition?: (cb: () => void) => unknown }).startViewTransition;
  if (!vt || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return swap();
  const r = themeButton.getBoundingClientRect();
  const root = document.documentElement;
  root.style.setProperty('--vt-x', `${Math.round(r.left + r.width / 2)}px`);
  root.style.setProperty('--vt-y', `${Math.round(r.top + r.height / 2)}px`);
  vt.call(document, swap);
});
window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', syncThemeButton);
syncThemeButton();

// Installable: the service worker caches the app shell only, never /api/.
if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost')) {
  window.addEventListener('load', () => { navigator.serviceWorker.register('/sw.js').catch(() => {}); });
}

void ctl.load();

let router: ReturnType<typeof createRouter> | undefined;

// Home page: a file chosen or dropped on its upload card opens in the converter, ready to pick a format.
const openInConverter = (files: FileList) => {
  pickFiles(files, ctl.chooseFile, say);
  window.location.hash = '#/convert';
};
// The format catalog on home reuses the list the converter loads (no second request).
const formatsReady = new Promise<FormatsResponse>((resolve, reject) => {
  const check = (s: ReturnType<typeof store.get>) => {
    if (s.data) resolve(s.data);
    else if (s.phase === 'loadFailed') reject(new Error('formats unavailable'));
  };
  check(store.get());
  store.subscribe(check);
});
formatsReady.catch(() => undefined);

// ---- Accounts: read the session once; login and logout reload the page so every cached limit refreshes ----
// (No top-level await: the bundle is a classic IIFE, so the startup is wrapped in an async function.)
void (async () => {
  const me = await fetchMe().catch(() => ANON_ME);
  try {
    renderAccountControl($('acct'), me, () => { void logout().catch(() => undefined).finally(() => { window.location.hash = '#/'; window.location.reload(); }); });
  } catch { /* the account control must never stop the app from starting */ }

  // ---- Routing: home grid, the converter, tool pages ----
  const mainEl = $('main');
  const app = createAppView({
    doc: document, appView: $('view-app'), convertView: $('view-convert'), mainEl,
    fetchTools, fetchStats, home: { onFiles: openInConverter, formats: () => formatsReady, quota: fetchQuota }, toolApi: { uploadTool, fetchJob, watchJob }, scrollTop: () => window.scrollTo(0, 0),
    auth: {
      me,
      api: { login, signup, logout, updateName, deleteAccount, fetchHistory, deleteJob },
      finish: (hash: string) => { window.location.hash = hash; window.location.reload(); },
    },
  });
  trackDepth(window);
  wireBack($('convert-back'));
  router = createRouter(window, app.onRoute);
  initHeader(window);
  // "Skip to content" must not touch the hash (it is the router's state).
  $('skip').addEventListener('click', e => { e.preventDefault(); mainEl.focus(); });
})();
