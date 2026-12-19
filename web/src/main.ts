import { fetchFormats, uploadJob, watchJob } from './api';
import { createController } from './controller';
import { createStore } from './state';
import { applyTheme, currentTheme, nextTheme, toggleLabel } from './theme';
import { dropClick, pickFiles } from './pick';
import { createView } from './ui';
import { h } from './dom';
import { renderHome } from './home';
import { createRouter, hashFor, type Route } from './router';
import { focusHeading, focusNeedsRestore } from './focus';
import { fetchTools } from './toolsApi';
import type { ToolsCatalog } from './tools-types';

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
  if (router.current().name !== 'convert') return;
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

// ---- Routing: home grid, the converter, tool pages ----
const appView = $('view-app');
const convertView = $('view-convert');
const mainEl = $('main');
let catalog: ToolsCatalog | null = null;
let catalogState: 'loading' | 'ready' | 'failed' = 'loading';
let catalogRequested = false;
let route: Route = { name: 'home' };

const homeLink = () => h('a', { class: 'back', href: '#/' }, 'Back to all tools');
function renderApp(forceFocus = false) {
  const restore = forceFocus || focusNeedsRestore(document, appView);
  appView.replaceChildren();
  if (route.name === 'home') {
    appView.append(renderHome(catalog, catalogState, () => { catalogRequested = false; loadCatalog(); }));
  } else if (route.name === 'tool') {
    const id = route.id;
    const tool = catalog?.tools.find(t => t.id === id);
    const page = h('section', { class: 'tpage' }, homeLink());
    if (tool) page.append(h('h1', { class: 'headline' }, tool.title), h('p', { class: 'sub' }, tool.blurb));
    else if (catalogState === 'loading') page.append(h('p', { role: 'status' }, 'This tool is loading…'));
    else if (catalogState === 'failed') page.append(h('p', { role: 'status' }, "Couldn't load the PDF tools."), h('button', { class: 'btn ghost', type: 'button', onclick: () => { catalogRequested = false; loadCatalog(); } }, 'Try again'));
    else page.append(h('h1', { class: 'headline' }, 'Tool not found'), h('p', { class: 'sub' }, "We don't have a tool by that name."));
    appView.append(page);
  } else if (route.name === 'notfound') {
    appView.append(h('section', { class: 'tpage' }, h('h1', { class: 'headline' }, 'Page not found'), h('p', { class: 'sub' }, "That page doesn't exist."), homeLink()));
  }
  if (restore && route.name !== 'convert') focusHeading(appView, mainEl);
}
function loadCatalog() {
  if (catalogRequested) return;
  catalogRequested = true;
  catalogState = 'loading';
  renderApp();
  fetchTools().then(c => { catalog = c; catalogState = 'ready'; }, () => { catalogState = 'failed'; }).then(() => renderApp());
}
let routed = false;
const router = createRouter(window, r => {
  const changed = routed && hashFor(r) !== hashFor(route);
  routed = true;
  route = r;
  convertView.hidden = r.name !== 'convert';
  appView.hidden = r.name === 'convert';
  document.title = r.name === 'convert' ? 'Convert a file · Convertly' : 'Convertly: free PDF tools and file converter';
  if (r.name !== 'convert') {
    if (catalogState !== 'ready') loadCatalog();
    renderApp(changed);
  } else if (changed) {
    focusHeading(convertView, mainEl);
  }
  if (changed) window.scrollTo(0, 0);
});
// "Skip to content" must not touch the hash (it is the router's state).
$('skip').addEventListener('click', e => { e.preventDefault(); mainEl.focus(); });
