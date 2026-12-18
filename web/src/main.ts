import { fetchFormats, uploadJob, watchJob } from './api';
import { createController } from './controller';
import { createStore } from './state';
import { applyTheme, currentTheme, nextTheme, toggleLabel } from './theme';
import { createView } from './ui';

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

// Choose a file: button, drag-and-drop, or paste.
$('browse').addEventListener('click', () => input.click());
input.addEventListener('change', () => {
  const file = input.files?.[0];
  if (file) ctl.chooseFile(file);
  input.value = ''; // allow choosing the same file again
});
drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
drop.addEventListener('dragleave', () => drop.classList.remove('over'));
drop.addEventListener('drop', e => {
  e.preventDefault();
  drop.classList.remove('over');
  const file = e.dataTransfer?.files[0];
  if (file) ctl.chooseFile(file);
});
// A file dropped outside the drop area must not navigate the browser away.
window.addEventListener('dragover', e => e.preventDefault());
window.addEventListener('drop', e => e.preventDefault());
document.addEventListener('paste', e => {
  const file = e.clipboardData?.files[0];
  if (file) ctl.chooseFile(file);
});

// Theme toggle (the choice is remembered; without one the device setting applies).
const themeButton = $('theme');
const syncThemeButton = () => { themeButton.textContent = toggleLabel(currentTheme(document, window)); };
themeButton.addEventListener('click', () => {
  applyTheme(document, nextTheme(currentTheme(document, window)));
  syncThemeButton();
});
window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', syncThemeButton);
syncThemeButton();

// Installable: the service worker caches the app shell only, never /api/.
if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost')) {
  window.addEventListener('load', () => { navigator.serviceWorker.register('/sw.js').catch(() => {}); });
}

void ctl.load();
