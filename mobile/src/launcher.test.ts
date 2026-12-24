import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createLauncher, HEALTH_TIMEOUT_MS } from './launcher';

const HTML = readFileSync('www/index.html', 'utf8');
const TUNNEL = 'https://abc-def.trycloudflare.com';

/** Load the real www/index.html body into jsdom (DOMParser + importNode: no innerHTML, scripts never run). */
function loadPage(): HTMLElement {
  const doc = new DOMParser().parseFromString(HTML, 'text/html');
  document.body.replaceChildren(...[...doc.body.childNodes].map(n => document.importNode(n, true)));
  return document.getElementById('app')!;
}

type Reply = { status: number; body: unknown } | Error | 'hang';

function fakes(saved: string | null = null) {
  const store = { value: saved };
  const replies: Reply[] = [];
  const prefs = {
    get: vi.fn(async () => store.value),
    set: vi.fn(async (v: string) => { store.value = v; }),
    clear: vi.fn(async () => { store.value = null; }),
  };
  const pending: Array<(r: { status: number; body: unknown }) => void> = [];
  const http = {
    get: vi.fn((_url: string, _timeoutMs: number) => {
      const r = replies.shift() ?? { status: 200, body: { status: 'ok' } };
      if (r === 'hang') return new Promise<{ status: number; body: unknown }>(res => { pending.push(res); });
      if (r instanceof Error) return Promise.reject(r);
      return Promise.resolve(r);
    }),
  };
  const go = vi.fn();
  return { store, replies, prefs, http, go, pending };
}

const $ = <T extends HTMLElement>(sel: string) => document.querySelector<T>(sel)!;
const visible = (sel: string) => !$(sel).hidden;
const flush = async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); };

function submit(value: string) {
  $<HTMLInputElement>('#server').value = value;
  $<HTMLFormElement>('#connect-form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
}

let root: HTMLElement;
beforeEach(() => { root = loadPage(); });
afterEach(() => { vi.useRealTimers(); });

describe('www/index.html', () => {
  it('has the strict CSP, the phone viewport, and no inline script, style or handler', () => {
    const doc = new DOMParser().parseFromString(HTML, 'text/html');
    const csp = doc.querySelector('meta[http-equiv="Content-Security-Policy"]')?.getAttribute('content');
    expect(csp).toBe("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'none'; base-uri 'none'; form-action 'none'");
    expect(doc.querySelector('meta[name="viewport"]')?.getAttribute('content'))
      .toBe('width=device-width, initial-scale=1, viewport-fit=cover');
    for (const s of doc.querySelectorAll('script')) {
      expect(s.getAttribute('src')).toBe('launcher.js');
      expect(s.textContent).toBe('');
    }
    expect(doc.querySelectorAll('style, [style]').length).toBe(0);
    for (const el of doc.querySelectorAll('*'))
      for (const a of el.getAttributeNames()) expect(a.startsWith('on')).toBe(false);
  });

  it('has the heading, a labelled field with helper text, a connect button and a polite status region', () => {
    expect($('h1').textContent).toBe('Convertly');
    const input = $<HTMLInputElement>('#server');
    expect($(`label[for="server"]`).textContent).toBe('Server address');
    expect(input.getAttribute('aria-describedby')).toContain('server-help');
    expect($('#server-help').textContent)
      .toBe('Paste the address your computer shows, e.g. https://….trycloudflare.com');
    expect($('#connect').textContent).toBe('Connect');
    expect($('#connect').getAttribute('type')).toBe('submit');
    expect($('#status').getAttribute('aria-live')).toBe('polite');
    // Nothing is shown until start() has read the saved address (no flash of the form for returning users).
    expect(visible('#form-view') || visible('#busy-view') || visible('#error-view')).toBe(false);
  });
});

describe('first run', () => {
  it('empty prefs: shows the form, focuses the field, fetches nothing', async () => {
    const f = fakes();
    await createLauncher({ ...f, root }).start();
    expect(visible('#form-view')).toBe(true);
    expect(visible('#busy-view')).toBe(false);
    expect(visible('#error-view')).toBe(false);
    expect(document.activeElement).toBe($('#server'));
    expect(f.http.get).not.toHaveBeenCalled();
    expect(f.go).not.toHaveBeenCalled();
  });

  it('valid submit: health check, then save ONLY the origin, then go once', async () => {
    const f = fakes();
    await createLauncher({ ...f, root }).start();
    submit('abc-def.trycloudflare.com/some/path?q=1');
    await flush();
    expect(f.http.get).toHaveBeenCalledTimes(1);
    expect(f.http.get).toHaveBeenCalledWith(`${TUNNEL}/api/health`, HEALTH_TIMEOUT_MS);
    expect(HEALTH_TIMEOUT_MS).toBe(8000);
    expect(f.prefs.set).toHaveBeenCalledTimes(1);
    expect(f.prefs.set).toHaveBeenCalledWith(TUNNEL);
    expect(f.go).toHaveBeenCalledTimes(1);
    expect(f.go).toHaveBeenCalledWith(TUNNEL);
    expect(f.prefs.set.mock.invocationCallOrder[0]).toBeLessThan(f.go.mock.invocationCallOrder[0]!);
  });

  it('shows "Connecting…" while the check runs', async () => {
    const f = fakes();
    f.replies.push('hang');
    await createLauncher({ ...f, root }).start();
    submit(TUNNEL);
    await flush();
    expect(visible('#busy-view')).toBe(true);
    expect(visible('#form-view')).toBe(false);
    expect($('#busy-view').textContent).toContain('Connecting…');
    expect($('#status').textContent).toContain('Connecting…');
  });

  it('accepts a JSON string body (native HTTP without a JSON content type)', async () => {
    const f = fakes();
    f.replies.push({ status: 200, body: '{"status":"ok"}' });
    await createLauncher({ ...f, root }).start();
    submit(TUNNEL);
    await flush();
    expect(f.go).toHaveBeenCalledWith(TUNNEL);
  });

  it.each<[string, Reply]>([
    ['network error', new Error('offline')],
    ['HTTP 502', { status: 502, body: { status: 'ok' } }],
    ['200 but not the health shape', { status: 200, body: '<html>tunnel page</html>' }],
    ['200 with status not ok', { status: 200, body: { status: 'down' } }],
    ['200 with null body', { status: 200, body: null }],
  ])('failed health check (%s): error shown, NOTHING saved, go not called', async (_n, reply) => {
    const f = fakes();
    f.replies.push(reply);
    await createLauncher({ ...f, root }).start();
    submit(TUNNEL);
    await flush();
    expect(visible('#error-view')).toBe(true);
    expect(visible('#form-view')).toBe(false);
    expect(document.activeElement).toBe($('#error-title'));
    expect(f.prefs.set).not.toHaveBeenCalled();
    expect(f.go).not.toHaveBeenCalled();
  });

  it('invalid URL: inline error, focus stays on the field, no network call', async () => {
    const f = fakes();
    await createLauncher({ ...f, root }).start();
    submit('https://evil-trycloudflare.com');
    await flush();
    expect(visible('#form-view')).toBe(true);
    const err = $('#server-error');
    expect(err.textContent!.length).toBeGreaterThan(5);
    expect($('#server').getAttribute('aria-invalid')).toBe('true');
    expect($('#server').getAttribute('aria-describedby')).toContain('server-error');
    expect(document.activeElement).toBe($('#server'));
    expect(f.http.get).not.toHaveBeenCalled();
    expect(f.prefs.set).not.toHaveBeenCalled();
    expect(f.go).not.toHaveBeenCalled();
  });

  it('the inline error clears once a valid address is submitted', async () => {
    const f = fakes();
    f.replies.push('hang');
    await createLauncher({ ...f, root }).start();
    submit('nope');
    await flush();
    submit(TUNNEL);
    await flush();
    expect($('#server-error').textContent).toBe('');
    expect($('#server').hasAttribute('aria-invalid')).toBe(false);
  });

  it('a second submit while checking is ignored', async () => {
    const f = fakes();
    f.replies.push('hang');
    await createLauncher({ ...f, root }).start();
    submit(TUNNEL);
    submit(TUNNEL);
    await flush();
    expect(f.http.get).toHaveBeenCalledTimes(1);
  });

  it('timeout counts as failure', async () => {
    vi.useFakeTimers();
    const f = fakes();
    f.replies.push('hang');
    await createLauncher({ ...f, root }).start();
    submit(TUNNEL);
    await flush();
    expect(visible('#busy-view')).toBe(true);
    await vi.advanceTimersByTimeAsync(HEALTH_TIMEOUT_MS - 1);
    expect(visible('#error-view')).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    expect(visible('#error-view')).toBe(true);
    // A reply arriving after the timeout must not navigate.
    f.pending[0]!({ status: 200, body: { status: 'ok' } });
    await flush();
    expect(f.go).not.toHaveBeenCalled();
    expect(f.prefs.set).not.toHaveBeenCalled();
  });
});

describe('returning user', () => {
  it('saved URL healthy: straight to go, form never shown, nothing re-saved', async () => {
    const f = fakes(TUNNEL);
    await createLauncher({ ...f, root }).start();
    expect(f.http.get).toHaveBeenCalledWith(`${TUNNEL}/api/health`, HEALTH_TIMEOUT_MS);
    expect(f.go).toHaveBeenCalledTimes(1);
    expect(f.go).toHaveBeenCalledWith(TUNNEL);
    expect(visible('#form-view')).toBe(false);
    expect(f.prefs.set).not.toHaveBeenCalled();
  });

  it('saved URL unreachable: error screen with Try again and Change address, showing the address', async () => {
    const f = fakes(TUNNEL);
    f.replies.push(new Error('offline'));
    await createLauncher({ ...f, root }).start();
    expect(visible('#error-view')).toBe(true);
    expect($('#error-title').textContent).toBe('Can’t reach your server');
    expect($('#retry').textContent).toBe('Try again');
    expect($('#change').textContent).toBe('Change address');
    expect($('#error-addr').textContent).toContain(TUNNEL);
    expect(f.go).not.toHaveBeenCalled();
  });

  it('Try again re-checks and goes on success', async () => {
    const f = fakes(TUNNEL);
    f.replies.push(new Error('offline'));
    await createLauncher({ ...f, root }).start();
    $('#retry').click();
    await flush();
    expect(f.http.get).toHaveBeenCalledTimes(2);
    expect(f.go).toHaveBeenCalledWith(TUNNEL);
  });

  it('Try again after a failed first-run submit saves on success', async () => {
    const f = fakes();
    f.replies.push(new Error('offline'));
    await createLauncher({ ...f, root }).start();
    submit(TUNNEL);
    await flush();
    expect(f.prefs.set).not.toHaveBeenCalled();
    $('#retry').click();
    await flush();
    expect(f.prefs.set).toHaveBeenCalledWith(TUNNEL);
    expect(f.go).toHaveBeenCalledWith(TUNNEL);
  });

  it('Try again that fails again keeps the error screen and refocuses its heading', async () => {
    const f = fakes(TUNNEL);
    f.replies.push(new Error('offline'), new Error('offline'));
    await createLauncher({ ...f, root }).start();
    $('#retry').click();
    await flush();
    expect(visible('#error-view')).toBe(true);
    expect(document.activeElement).toBe($('#error-title'));
    expect(f.go).not.toHaveBeenCalled();
  });

  it('Change address clears prefs and shows an empty, focused form', async () => {
    const f = fakes(TUNNEL);
    f.replies.push(new Error('offline'));
    await createLauncher({ ...f, root }).start();
    $<HTMLInputElement>('#server').value = TUNNEL; // pretend it was prefilled
    $('#change').click();
    await flush();
    expect(f.prefs.clear).toHaveBeenCalledTimes(1);
    expect(f.store.value).toBeNull();
    expect(visible('#form-view')).toBe(true);
    expect(visible('#error-view')).toBe(false);
    expect($<HTMLInputElement>('#server').value).toBe('');
    expect(document.activeElement).toBe($('#server'));
    expect(f.go).not.toHaveBeenCalled();
  });

  it.each(['javascript:alert(1)', 'https://evil-trycloudflare.com', 'https://u:p@x.trycloudflare.com'])(
    'a saved value that fails validation (%s) is never fetched or navigated to', async bad => {
      const f = fakes(bad);
      await createLauncher({ ...f, root }).start();
      expect(f.http.get).not.toHaveBeenCalled();
      expect(f.go).not.toHaveBeenCalled();
      expect(f.prefs.clear).toHaveBeenCalled();
      expect(visible('#form-view')).toBe(true);
      expect(document.body.textContent).not.toContain(bad);
    });

  it('a prefs read failure falls back to the form', async () => {
    const f = fakes();
    f.prefs.get.mockRejectedValueOnce(new Error('storage'));
    await createLauncher({ ...f, root }).start();
    expect(visible('#form-view')).toBe(true);
    expect(f.go).not.toHaveBeenCalled();
  });
});

describe('destroy()', () => {
  it('removes every listener it added (same element, type and function)', async () => {
    const added: Array<[EventTarget, string, unknown]> = [];
    const removed: Array<[EventTarget, string, unknown]> = [];
    const add = vi.spyOn(EventTarget.prototype, 'addEventListener').mockImplementation(function (this: EventTarget, t, fn) {
      added.push([this, t, fn]);
    });
    const rem = vi.spyOn(EventTarget.prototype, 'removeEventListener').mockImplementation(function (this: EventTarget, t, fn) {
      removed.push([this, t, fn]);
    });
    try {
      const l = createLauncher({ ...fakes(), root });
      expect(added.length).toBeGreaterThanOrEqual(3);
      l.destroy();
      for (const [el, t, fn] of added)
        expect(removed.some(([e2, t2, f2]) => e2 === el && t2 === t && f2 === fn)).toBe(true);
    } finally {
      add.mockRestore();
      rem.mockRestore();
    }
  });

  it('removes listeners: submit, Try again and Change address do nothing afterwards', async () => {
    const f = fakes(TUNNEL);
    f.replies.push(new Error('offline'));
    const l = createLauncher({ ...f, root });
    await l.start();
    l.destroy();
    $('#retry').click();
    $('#change').click();
    submit(TUNNEL);
    await flush();
    expect(f.http.get).toHaveBeenCalledTimes(1);
    expect(f.prefs.clear).not.toHaveBeenCalled();
    expect(f.go).not.toHaveBeenCalled();
    expect(visible('#error-view')).toBe(true);
  });

  it('a health check finishing after destroy neither saves, navigates nor changes the screen', async () => {
    const f = fakes();
    f.replies.push('hang');
    const l = createLauncher({ ...f, root });
    await l.start();
    submit(TUNNEL);
    await flush();
    l.destroy();
    f.pending[0]!({ status: 200, body: { status: 'ok' } });
    await flush();
    expect(f.prefs.set).not.toHaveBeenCalled();
    expect(f.go).not.toHaveBeenCalled();
    expect(visible('#busy-view')).toBe(true);
  });

  it('a start() whose prefs read resolves after destroy does nothing', async () => {
    const f = fakes(TUNNEL);
    let release!: (v: string | null) => void;
    f.prefs.get.mockImplementationOnce(() => new Promise(r => { release = r; }));
    const l = createLauncher({ ...f, root });
    const p = l.start();
    l.destroy();
    release(TUNNEL);
    await p;
    expect(f.http.get).not.toHaveBeenCalled();
    expect(visible('#form-view') || visible('#busy-view') || visible('#error-view')).toBe(false);
  });

  it('destroy clears the timeout timer', async () => {
    vi.useFakeTimers();
    const f = fakes();
    f.replies.push('hang');
    const l = createLauncher({ ...f, root });
    await l.start();
    submit(TUNNEL);
    await flush();
    const during = vi.getTimerCount(); // jsdom keeps timers of its own, so compare relative to this
    l.destroy();
    expect(vi.getTimerCount()).toBe(during - 1);
    // And nothing fires later.
    await vi.advanceTimersByTimeAsync(HEALTH_TIMEOUT_MS * 2);
    expect(f.go).not.toHaveBeenCalled();
    expect(visible('#error-view')).toBe(false);
  });
});

describe('safety', () => {
  it('no element ever has a style attribute (CSP), in every state', async () => {
    const f = fakes();
    f.replies.push(new Error('offline'), 'hang');
    await createLauncher({ ...f, root }).start();
    expect(document.querySelectorAll('[style]').length).toBe(0);
    submit('bad');
    await flush();
    expect(document.querySelectorAll('[style]').length).toBe(0);
    submit(TUNNEL);
    await flush();
    expect(document.querySelectorAll('[style]').length).toBe(0);
    $('#retry').click();
    await flush();
    expect(document.querySelectorAll('[style]').length).toBe(0);
  });

  it('page text never contains entered userinfo', async () => {
    const f = fakes();
    await createLauncher({ ...f, root }).start();
    submit('https://alice:hunter2@abc-def.trycloudflare.com');
    await flush();
    expect(document.body.textContent).not.toContain('hunter2');
    expect(document.body.textContent).not.toContain('alice');
    expect(f.http.get).not.toHaveBeenCalled();
    expect(f.prefs.set).not.toHaveBeenCalled();
  });

  it('markup typed as the address is never parsed (textContent only)', async () => {
    const f = fakes();
    await createLauncher({ ...f, root }).start();
    const before = document.querySelectorAll('*').length;
    submit('<img src=x onerror="window.__pwned=1">');
    await flush();
    expect(document.querySelector('img')).toBeNull();
    expect(document.querySelectorAll('*').length).toBe(before);
    expect((window as unknown as { __pwned?: number }).__pwned).toBeUndefined();
    expect($('#server-error').textContent!.length).toBeGreaterThan(5);
  });
});

describe('built-in server address (defaultServer)', () => {
  const BUILT_IN = 'https://new-link.trycloudflare.com';
  const OLD = 'https://old-link.trycloudflare.com';

  it('first run: connects to the built-in address straight away, saves it, goes there', async () => {
    const f = fakes();
    await createLauncher({ ...f, root, defaultServer: BUILT_IN }).start();
    await flush();
    expect(f.http.get).toHaveBeenCalledTimes(1);
    expect(f.http.get).toHaveBeenCalledWith(`${BUILT_IN}/api/health`, HEALTH_TIMEOUT_MS);
    expect(f.prefs.set).toHaveBeenCalledWith(BUILT_IN);
    expect(f.go).toHaveBeenCalledWith(BUILT_IN);
  });

  it('saved address works: uses it, never tries the built-in one', async () => {
    const f = fakes(OLD);
    await createLauncher({ ...f, root, defaultServer: BUILT_IN }).start();
    await flush();
    expect(f.http.get).toHaveBeenCalledTimes(1);
    expect(f.go).toHaveBeenCalledWith(OLD);
  });

  it('saved address is dead: falls back to the built-in one and saves it', async () => {
    const f = fakes(OLD);
    f.replies.push(new Error('gone'));
    await createLauncher({ ...f, root, defaultServer: BUILT_IN }).start();
    await flush();
    expect(f.http.get).toHaveBeenNthCalledWith(1, `${OLD}/api/health`, HEALTH_TIMEOUT_MS);
    expect(f.http.get).toHaveBeenNthCalledWith(2, `${BUILT_IN}/api/health`, HEALTH_TIMEOUT_MS);
    expect(f.prefs.set).toHaveBeenCalledWith(BUILT_IN);
    expect(f.go).toHaveBeenCalledTimes(1);
    expect(f.go).toHaveBeenCalledWith(BUILT_IN);
  });

  it('both dead: error shows the built-in address; nothing saved; Change fills the field with it', async () => {
    const f = fakes(OLD);
    f.replies.push(new Error('gone'), new Error('also gone'));
    await createLauncher({ ...f, root, defaultServer: BUILT_IN }).start();
    await flush();
    expect(visible('#error-view')).toBe(true);
    expect($('#error-addr').textContent).toBe(`Address: ${BUILT_IN}`);
    expect(f.prefs.set).not.toHaveBeenCalled();
    expect(f.go).not.toHaveBeenCalled();
    $('#change').click();
    await flush();
    expect(visible('#form-view')).toBe(true);
    expect($<HTMLInputElement>('#server').value).toBe(BUILT_IN);
  });

  it('saved equals built-in and is dead: tried once only', async () => {
    const f = fakes(BUILT_IN);
    f.replies.push(new Error('gone'));
    await createLauncher({ ...f, root, defaultServer: BUILT_IN }).start();
    await flush();
    expect(f.http.get).toHaveBeenCalledTimes(1);
    expect(visible('#error-view')).toBe(true);
  });

  it.each(['', 'https://evil.example.com', 'not a url'])('an empty or disallowed built-in address (%j) is ignored', async bad => {
    const f = fakes();
    await createLauncher({ ...f, root, defaultServer: bad }).start();
    await flush();
    expect(f.http.get).not.toHaveBeenCalled();
    expect(visible('#form-view')).toBe(true);
    expect($<HTMLInputElement>('#server').value).toBe('');
  });
});
