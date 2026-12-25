import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createAppView } from './appview';
import { ANON_ME } from './auth';
import type { Route } from './router';
import type { ToolApi } from './toolController';
import type { ToolsCatalog } from './tools-types';

const tool = (id: string, title: string) => ({ id, group: 'g', title, blurb: 'b', accepts: ['pdf'], min_files: 1, max_files: 1, ordered: false, note: '', options: [] });
const catalog: ToolsCatalog = { groups: [{ id: 'g', title: 'G' }], tools: [tool('merge', 'Merge PDF'), tool('split', 'Split PDF')], max_mb: 50 };

let appEl: HTMLElement, convertEl: HTMLElement, mainEl: HTMLElement, outside: HTMLButtonElement;
let scrollTop: ReturnType<typeof vi.fn>;
let toolApi: ToolApi;
let pending: Array<{ ok: (c: ToolsCatalog) => void; fail: () => void }>;

function setup() {
  document.body.replaceChildren();
  outside = document.createElement('button');
  mainEl = document.createElement('main'); appEl = document.createElement('div'); convertEl = document.createElement('div');
  const ch1 = document.createElement('h1'); convertEl.append(ch1);
  mainEl.append(appEl, convertEl); document.body.append(outside, mainEl);
  scrollTop = vi.fn(); pending = [];
  const fetchTools = () => new Promise<ToolsCatalog>((ok, fail) => pending.push({ ok, fail: () => fail(new Error('x')) }));
  toolApi = {
    uploadTool: vi.fn(() => ({ promise: new Promise<{ job_id: string }>(() => {}), abort: vi.fn() })),
    fetchJob: vi.fn(), watchJob: vi.fn(() => vi.fn()),
  };
  const auth = { me: ANON_ME, finish: vi.fn(), api: { login: vi.fn(), signup: vi.fn(), updateName: vi.fn(), logout: vi.fn(), deleteAccount: vi.fn(), fetchHistory: vi.fn(async () => []), deleteJob: vi.fn() } };
  return createAppView({ doc: document, appView: appEl, convertView: convertEl, mainEl, fetchTools, toolApi, scrollTop: scrollTop as () => void, auth });
}
const flush = () => new Promise(r => setTimeout(r, 0));
const focused = () => document.activeElement;
const h1 = () => appEl.querySelector('h1');
const go = (v: ReturnType<typeof setup>, r: Route) => v.onRoute(r);
async function loaded(v: ReturnType<typeof setup>) { pending[0]!.ok(catalog); await flush(); void v; }

beforeEach(() => { document.title = ''; });

describe('appview focus and scroll', () => {
  it('does not steal focus on initial load, nor when the catalog finishes', async () => {
    const v = setup();
    go(v, { name: 'home' });
    expect(focused()).toBe(document.body);
    await loaded(v);
    expect(focused()).toBe(document.body);
    expect(scrollTop).not.toHaveBeenCalled();
  });

  it('moves focus to the heading and scrolls when navigating from a focused control on home', async () => {
    const v = setup(); go(v, { name: 'home' }); await loaded(v);
    appEl.querySelector<HTMLButtonElement>('.hdrop button')!.focus();
    go(v, { name: 'tool', id: 'merge' });
    expect(focused()).toBe(h1());
    expect(h1()!.textContent).toBe('Merge PDF');
    expect(scrollTop).toHaveBeenCalledTimes(1);
  });

  it('tool -> tool scrolls to top and focuses the new heading', async () => {
    const v = setup(); go(v, { name: 'tool', id: 'merge' }); await loaded(v);
    go(v, { name: 'tool', id: 'split' });
    expect(h1()!.textContent).toBe('Split PDF');
    expect(focused()).toBe(h1());
    expect(scrollTop).toHaveBeenCalledTimes(1);
  });

  it('home <-> notfound counts as a navigation', async () => {
    const v = setup(); go(v, { name: 'home' }); await loaded(v);
    go(v, { name: 'notfound' });
    expect(focused()).toBe(h1());
    expect(h1()!.textContent).toBe('Page not found');
    go(v, { name: 'home' });
    expect(focused()).toBe(h1());
    expect(scrollTop).toHaveBeenCalledTimes(2);
  });

  it('Try again on a tool route ends with focus on the real heading', async () => {
    const v = setup(); go(v, { name: 'tool', id: 'merge' });
    pending[0]!.fail(); await flush();
    const retry = [...appEl.querySelectorAll('button')].find(b => b.textContent === 'Try again')!;
    retry.focus(); retry.click();
    expect(focused()).toBe(mainEl); // loading: no heading yet, focus parked on main
    pending[1]!.ok(catalog); await flush();
    expect(focused()).toBe(h1());
    expect(h1()!.textContent).toBe('Merge PDF');
  });

  it('a same-route re-render does not steal focus from elsewhere', async () => {
    const v = setup(); go(v, { name: 'home' });
    outside.focus();
    await loaded(v);
    expect(focused()).toBe(outside);
  });

  it('convert route: no focus move on first load, heading focus on navigation', () => {
    const v = setup(); go(v, { name: 'convert' });
    expect(focused()).toBe(document.body);
    go(v, { name: 'home' }); go(v, { name: 'convert' });
    expect(focused()).toBe(convertEl.querySelector('h1'));
  });
});

describe('appview tool pages', () => {
  it('renders the generic tool page for a catalog tool, titled after it', async () => {
    const v = setup(); go(v, { name: 'tool', id: 'merge' }); await loaded(v);
    expect(h1()!.textContent).toBe('Merge PDF');
    expect(appEl.querySelector('.tdrop')).not.toBeNull();
    expect(appEl.querySelector<HTMLButtonElement>('button.run')!.textContent).toBe('Merge PDF');
    expect(document.title).toBe('Merge PDF · Convertly');
  });

  it('unknown tool ids show not found, without a tool page', async () => {
    const v = setup(); go(v, { name: 'tool', id: 'nope' }); await loaded(v);
    expect(h1()!.textContent).toBe('Tool not found');
    expect(appEl.querySelector('.tdrop')).toBeNull();
  });

  it('leaving a tool page tears it down (no paste handling, upload aborted)', async () => {
    const v = setup(); go(v, { name: 'tool', id: 'split' }); await loaded(v);
    const input = appEl.querySelector<HTMLInputElement>('input[type="file"]')!;
    Object.defineProperty(input, 'files', { value: [new File(['x'], 'a.pdf')], configurable: true });
    input.dispatchEvent(new Event('change'));
    appEl.querySelector<HTMLButtonElement>('button.run')!.click();
    expect(toolApi.uploadTool).toHaveBeenCalledTimes(1);
    const abort = (toolApi.uploadTool as ReturnType<typeof vi.fn>).mock.results[0]!.value.abort;
    go(v, { name: 'home' });
    expect(abort).toHaveBeenCalled();
    const paste = new Event('paste') as Event & { clipboardData: unknown };
    Object.defineProperty(paste, 'clipboardData', { value: { files: [new File(['x'], 'b.pdf')] } });
    document.dispatchEvent(paste);
    expect(appEl.querySelector('.tdrop')).toBeNull();
  });
});

describe('account routes', () => {
  it('renders the login page inside the app view', () => {
    const v = setup(); go(v, { name: 'login' });
    expect(appEl.hidden).toBe(false);
    expect(h1()!.textContent).toBe('Log in');
  });
  it('renders the signup page', () => {
    const v = setup(); go(v, { name: 'signup' });
    expect(h1()!.textContent).toBe('Create your account');
  });
  it('redirects the account page to login when logged out', () => {
    window.location.hash = '#/account';
    const v = setup(); go(v, { name: 'account' });
    expect(window.location.hash).toBe('#/login');
    expect(h1()).toBeNull();
    expect(sessionStorage.getItem('cv_return')).toBe('#/account');
  });
});
