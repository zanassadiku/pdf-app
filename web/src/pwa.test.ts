import { existsSync, readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';

describe('manifest', () => {
  const manifest = JSON.parse(readFileSync('public/manifest.webmanifest', 'utf8'));
  it('is installable: name, start_url, standalone, 192 and 512 PNG icons that exist', () => {
    expect(manifest).toMatchObject({ name: 'Convertly', start_url: '/', display: 'standalone' });
    const sizes = manifest.icons.map((i: { sizes: string }) => i.sizes);
    expect(sizes).toEqual(expect.arrayContaining(['192x192', '512x512']));
    for (const icon of manifest.icons) expect(existsSync(`public${icon.src}`)).toBe(true);
  });
  it('has a maskable icon', () => {
    expect(manifest.icons.some((i: { purpose?: string }) => i.purpose === 'maskable')).toBe(true);
  });
});

describe('content security policy', () => {
  it('allows images from this origin only (no data: URLs: nothing in the app uses them)', () => {
    const csp = /Content-Security-Policy "([^"]+)"/.exec(readFileSync('security.inc', 'utf8'))![1]!;
    expect(csp).toContain("img-src 'self';");
    expect(csp).not.toContain('data:');
  });
});

describe('service worker', () => {
  function load() {
    const handlers: Record<string, (e: unknown) => void> = {};
    const self = { addEventListener: (t: string, fn: (e: unknown) => void) => { handlers[t] = fn; }, location: { origin: 'https://x.test' } };
    new Function('self', 'caches', 'fetch', 'URL', readFileSync('public/sw.js', 'utf8'))(self, {}, vi.fn(() => new Promise(() => {})), URL);
    return handlers;
  }
  const request = (url: string, method = 'GET') => ({ request: { url, method }, respondWith: vi.fn() });

  it('never handles API requests, non-GET requests, or other origins', () => {
    const { fetch } = load();
    for (const e of [request('https://x.test/api/jobs/abc/download'), request('https://x.test/api/formats'),
      request('https://x.test/', 'POST'), request('https://evil.test/app.js')]) {
      fetch!(e);
      expect(e.respondWith).not.toHaveBeenCalled();
    }
  });
  it('handles same-origin GETs for the shell', () => {
    const { fetch } = load();
    const e = request('https://x.test/styles.css');
    fetch!(e);
    expect(e.respondWith).toHaveBeenCalledOnce();
  });
});
