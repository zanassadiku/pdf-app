import { parseServerUrl } from './allowed';

export const HEALTH_TIMEOUT_MS = 8000;

export interface LauncherDeps {
  /** Stores ONLY the validated server origin. */
  prefs: { get(): Promise<string | null>; set(v: string): Promise<void>; clear(): Promise<void> };
  /** Native HTTP (no CORS); `body` is parsed JSON when the server says JSON, else a string. */
  http: { get(url: string, timeoutMs: number): Promise<{ status: number; body: unknown }> };
  /** Leave the launcher for `url` (real impl: window.location.href). Only ever given a validated origin. */
  go(url: string): void;
  /** Contains the markup of www/index.html. */
  root: HTMLElement;
  /** Address baked in at build time: tried on first run, and when the saved one stops answering. */
  defaultServer?: string;
}

export interface Launcher { start(): Promise<void>; destroy(): void }

/** `GET /api/health` answers `{"status": "ok"}` with HTTP 200 (backend/app/main.py). Anything else is a failure. */
export function isHealthy(status: number, body: unknown): boolean {
  if (status !== 200) return false;
  let data = body;
  if (typeof data === 'string') {
    try { data = JSON.parse(data); } catch { return false; }
  }
  return typeof data === 'object' && data !== null && (data as { status?: unknown }).status === 'ok';
}

type View = 'form' | 'busy' | 'error';

export function createLauncher(deps: LauncherDeps): Launcher {
  const { prefs, http, go, root } = deps;
  const builtIn = deps.defaultServer ? parseServerUrl(deps.defaultServer) : null;
  const defaultOrigin = builtIn && builtIn.ok ? builtIn.origin : null;
  const q = <T extends HTMLElement>(sel: string): T => {
    const el = root.querySelector<T>(sel);
    if (!el) throw new Error(`launcher markup is missing ${sel}`);
    return el;
  };
  const views: Record<View, HTMLElement> = { form: q('#form-view'), busy: q('#busy-view'), error: q('#error-view') };
  const form = q<HTMLFormElement>('#connect-form');
  const input = q<HTMLInputElement>('#server');
  const fieldError = q('#server-error');
  const errorTitle = q('#error-title');
  const errorAddr = q('#error-addr');
  const busyTitle = q('#busy-title');
  const retryBtn = q<HTMLButtonElement>('#retry');
  const changeBtn = q<HTMLButtonElement>('#change');
  const status = q('#status');

  let destroyed = false;
  let checking = false;
  let run = 0; // bumps on every check and on destroy; a stale result compares unequal and is dropped
  let timer: ReturnType<typeof setTimeout> | undefined;
  /** The address on the error screen and whether a successful retry should save it (first-run submit). */
  let current: { origin: string; save: boolean } | null = null;

  const show = (view: View) => {
    for (const [name, el] of Object.entries(views)) el.hidden = name !== view;
  };
  const say = (text: string) => { status.textContent = text; };

  const clearFieldError = () => {
    fieldError.textContent = '';
    input.removeAttribute('aria-invalid');
  };

  const showForm = (opts: { clear: boolean }) => {
    current = null;
    if (opts.clear) input.value = defaultOrigin ?? '';
    clearFieldError();
    show('form');
    say('');
    input.focus();
  };

  const showError = (origin: string) => {
    errorAddr.textContent = `Address: ${origin}`;
    show('error');
    say('Can’t reach your server.');
    errorTitle.focus();
  };

  const healthCheck = (origin: string): Promise<boolean> =>
    new Promise(resolve => {
      timer = setTimeout(() => resolve(false), HEALTH_TIMEOUT_MS);
      http.get(`${origin}/api/health`, HEALTH_TIMEOUT_MS).then(
        r => resolve(isHealthy(r.status, r.body)),
        () => resolve(false),
      );
    });

  /** `fallback`: when `origin` fails, try this one next (saving it if it answers) before showing the error. */
  const check = async (origin: string, save: boolean, fallback?: string) => {
    if (destroyed || checking) return;
    checking = true;
    const mine = ++run;
    current = { origin, save };
    show('busy');
    say('Connecting…');
    busyTitle.focus();

    const ok = await healthCheck(origin);
    clearTimeout(timer);
    timer = undefined;
    if (destroyed || mine !== run) return;
    checking = false;

    if (!ok && fallback && fallback !== origin) { await check(fallback, true); return; }
    if (!ok) { showError(origin); return; }
    if (save) {
      try { await prefs.set(origin); } catch { /* still usable this session; asked again next launch */ }
      if (destroyed || mine !== run) return;
    }
    go(origin);
  };

  const onSubmit = (e: Event) => {
    e.preventDefault();
    if (destroyed || checking) return;
    const parsed = parseServerUrl(input.value);
    if (!parsed.ok) {
      fieldError.textContent = parsed.reason;
      input.setAttribute('aria-invalid', 'true');
      say(parsed.reason);
      input.focus();
      return;
    }
    clearFieldError();
    void check(parsed.origin, true);
  };

  const onRetry = () => {
    if (destroyed || checking || !current) return;
    void check(current.origin, current.save);
  };

  const onChange = async () => {
    if (destroyed || checking) return;
    current = null;
    try { await prefs.clear(); } catch { /* the form still lets them enter a new one */ }
    if (destroyed) return;
    showForm({ clear: true });
  };

  form.addEventListener('submit', onSubmit);
  retryBtn.addEventListener('click', onRetry);
  changeBtn.addEventListener('click', onChange);

  return {
    async start() {
      let saved: string | null = null;
      try { saved = await prefs.get(); } catch { saved = null; }
      if (destroyed) return;
      if (!saved) {
        if (defaultOrigin) await check(defaultOrigin, true);
        else showForm({ clear: true });
        return;
      }
      const parsed = parseServerUrl(saved);
      if (!parsed.ok) {
        // Never fetch or navigate to something that fails today's allow-list.
        try { await prefs.clear(); } catch { /* ignore */ }
        if (destroyed) return;
        if (defaultOrigin) await check(defaultOrigin, true);
        else showForm({ clear: true });
        return;
      }
      await check(parsed.origin, false, defaultOrigin ?? undefined);
    },
    destroy() {
      if (destroyed) return;
      destroyed = true;
      run++;
      clearTimeout(timer);
      timer = undefined;
      form.removeEventListener('submit', onSubmit);
      retryBtn.removeEventListener('click', onRetry);
      changeBtn.removeEventListener('click', onChange);
    },
  };
}
