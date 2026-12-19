import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createAppView } from './appview';
import type { Route } from './router';
import type { ToolsCatalog } from './tools-types';

const tool = (id: string, title: string) => ({ id, group: 'g', title, blurb: 'b', accepts: ['pdf'], min_files: 1, max_files: 1, ordered: false, note: '', options: [] });
const catalog: ToolsCatalog = { groups: [{ id: 'g', title: 'G' }], tools: [tool('merge', 'Merge PDF'), tool('split', 'Split PDF')], max_mb: 50 };

let appEl: HTMLElement, convertEl: HTMLElement, mainEl: HTMLElement, outside: HTMLButtonElement;
let scrollTop: ReturnType<typeof vi.fn>;
let pending: Array<{ ok: (c: ToolsCatalog) => void; fail: () => void }>;

function setup() {
  document.body.replaceChildren();
  outside = document.createElement('button');
  mainEl = document.createElement('main'); appEl = document.createElement('div'); convertEl = document.createElement('div');
  const ch1 = document.createElement('h1'); convertEl.append(ch1);
  mainEl.append(appEl, convertEl); document.body.append(outside, mainEl);
  scrollTop = vi.fn(); pending = [];
  const fetchTools = () => new Promise<ToolsCatalog>((ok, fail) => pending.push({ ok, fail: () => fail(new Error('x')) }));
  return createAppView({ doc: document, appView: appEl, convertView: convertEl, mainEl, fetchTools, scrollTop: scrollTop as () => void });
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

  it('moves focus to the heading and scrolls when navigating via a card', async () => {
    const v = setup(); go(v, { name: 'home' }); await loaded(v);
    appEl.querySelector<HTMLAnchorElement>('a[href="#/t/merge"]')!.focus();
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
