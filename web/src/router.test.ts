import { describe, expect, it, vi } from 'vitest';
import { createRouter, hashFor, parseHash, type Route } from './router';

describe('parseHash', () => {
  const table: [string, Route][] = [
    ['', { name: 'home' }],
    ['#', { name: 'home' }],
    ['#/', { name: 'home' }],
    ['#/convert', { name: 'convert' }],
    ['#/t/merge', { name: 'tool', id: 'merge' }],
    ['#/t/remove-pages', { name: 'tool', id: 'remove-pages' }],
    ['#/t/', { name: 'notfound' }],
    ['#/t/../x', { name: 'notfound' }],
    ['#/t/Merge', { name: 'notfound' }],
    ['#/t/a/b', { name: 'notfound' }],
    ['#/t/' + 'a'.repeat(41), { name: 'notfound' }],
    ['#/nope', { name: 'notfound' }],
    ['#/convert/x', { name: 'notfound' }],
    ['#/login', { name: 'login' }],
    ['#/signup', { name: 'signup' }],
    ['#/account', { name: 'account' }],
    ['#/login/x', { name: 'notfound' }],
  ];
  it.each(table)('%j', (hash, route) => expect(parseHash(hash)).toEqual(route));
  it('accepts a 40-character id', () => expect(parseHash('#/t/' + 'a'.repeat(40))).toEqual({ name: 'tool', id: 'a'.repeat(40) }));
});

describe('hashFor', () => {
  it('round-trips', () => {
    for (const r of [{ name: 'home' }, { name: 'convert' }, { name: 'tool', id: 'split' }, { name: 'login' }, { name: 'signup' }, { name: 'account' }] as Route[]) {
      expect(parseHash(hashFor(r))).toEqual(r);
    }
    expect(hashFor({ name: 'home' })).toBe('#/');
    expect(hashFor({ name: 'tool', id: 'split' })).toBe('#/t/split');
  });
});

describe('createRouter', () => {
  const fire = (hash: string) => { window.location.hash = hash; window.dispatchEvent(new Event('hashchange')); };
  it('calls onRoute immediately and on hashchange, and stop() detaches', () => {
    window.location.hash = '';
    const seen: Route[] = [];
    const r = createRouter(window, x => seen.push(x));
    expect(seen).toEqual([{ name: 'home' }]);
    fire('#/convert');
    expect(seen.at(-1)).toEqual({ name: 'convert' });
    expect(r.current()).toEqual({ name: 'convert' });
    r.stop();
    const n = seen.length;
    fire('#/t/merge');
    expect(seen.length).toBe(n);
  });
  it('go() sets the hash', () => {
    window.location.hash = '';
    const r = createRouter(window, vi.fn());
    r.go({ name: 'tool', id: 'split' });
    expect(window.location.hash).toBe('#/t/split');
    r.stop();
  });
});
