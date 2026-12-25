import { describe, expect, it, vi } from 'vitest';
import { createRouter, hashFor, parseHash, type Route } from './router';

describe('parseHash', () => {
  const table: [string, Route][] = [
    ['', { name: 'home' }],
    ['#', { name: 'home' }],
    ['#/', { name: 'home' }],
    ['#/convert', { name: 'convert' }],
    ['#/t/merge', { name: 'notfound' }],
    ['#/t/', { name: 'notfound' }],
    ['#/terms', { name: 'terms' }],
    ['#/privacy', { name: 'privacy' }],
    ['#/how', { name: 'how' }],
    ['#/nope', { name: 'notfound' }],
    ['#/convert/x', { name: 'notfound' }],
    ['#/login', { name: 'login' }],
    ['#/signup', { name: 'signup' }],
    ['#/account', { name: 'account' }],
    ['#/login/x', { name: 'notfound' }],
    ['#/forgot', { name: 'forgot' }],
    ['#/forgot/x', { name: 'notfound' }],
    ['#/reset/AbC_123-abcdefghij', { name: 'reset', token: 'AbC_123-abcdefghij' }],
    ['#/reset', { name: 'notfound' }],
    ['#/reset/', { name: 'notfound' }],
    ['#/reset/short', { name: 'notfound' }],
    [`#/reset/${'a'.repeat(129)}`, { name: 'notfound' }],
    ['#/reset/abcdefghijklmnop/x', { name: 'notfound' }],
    ['#/reset/abcdefghij<script>', { name: 'notfound' }],
  ];
  it.each(table)('%j', (hash, route) => expect(parseHash(hash)).toEqual(route));
});

describe('hashFor', () => {
  it('round-trips', () => {
    for (const r of [{ name: 'home' }, { name: 'convert' }, { name: 'how' }, { name: 'terms' }, { name: 'privacy' }, { name: 'login' }, { name: 'signup' }, { name: 'account' }, { name: 'forgot' }, { name: 'reset', token: 'x'.repeat(43) }] as Route[]) {
      expect(parseHash(hashFor(r))).toEqual(r);
    }
    expect(hashFor({ name: 'home' })).toBe('#/');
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
    fire('#/how');
    expect(seen.length).toBe(n);
  });
  it('go() sets the hash', () => {
    window.location.hash = '';
    const r = createRouter(window, vi.fn());
    r.go({ name: 'how' });
    expect(window.location.hash).toBe('#/how');
    r.stop();
  });
});
