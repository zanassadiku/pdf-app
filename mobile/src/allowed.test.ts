import { describe, expect, it } from 'vitest';
import { ALLOWED_HOST_PATTERNS, parseServerUrl } from './allowed';
import capConfig from '../capacitor.config';

describe('ALLOWED_HOST_PATTERNS', () => {
  it('is exactly the quick-tunnel wildcard plus the two test hosts', () => {
    expect([...ALLOWED_HOST_PATTERNS]).toEqual(['*.trycloudflare.com', 'localhost', '10.0.2.2']);
  });

  it('is exactly what the Capacitor WebView may navigate to', () => {
    expect(capConfig.server?.allowNavigation).toEqual([...ALLOWED_HOST_PATTERNS]);
    expect(capConfig.server?.cleartext).toBe(false);
    expect(capConfig.android?.webContentsDebuggingEnabled).toBe(false);
    expect(capConfig.android?.allowMixedContent).toBe(false);
  });
});

describe('parseServerUrl accepts', () => {
  it.each([
    ['abc-def.trycloudflare.com', 'https://abc-def.trycloudflare.com'],
    ['https://x.trycloudflare.com/', 'https://x.trycloudflare.com'],
    ['x.trycloudflare.com/path?q=1', 'https://x.trycloudflare.com'],
    ['https://x.trycloudflare.com/a/b?c=d#frag', 'https://x.trycloudflare.com'],
    ['  https://X.TryCloudflare.COM  ', 'https://x.trycloudflare.com'],
    ['https://a.b.trycloudflare.com', 'https://a.b.trycloudflare.com'],
    ['http://localhost:8090', 'http://localhost:8090'],
    ['http://10.0.2.2:8090', 'http://10.0.2.2:8090'],
    ['https://localhost', 'https://localhost'],
    ['localhost:8090', 'https://localhost:8090'],
  ])('%s -> %s', (input, origin) => {
    const r = parseServerUrl(input);
    expect(r).toEqual({ ok: true, url: origin, origin });
  });
});

describe('parseServerUrl rejects', () => {
  it.each([
    ['http://x.trycloudflare.com'],
    ['https://trycloudflare.com'],
    ['https://.trycloudflare.com'],
    ['https://evil-trycloudflare.com'],
    ['https://x.trycloudflare.com.evil.io'],
    ['https://x.trycloudflare.com.'],
    ['https://user:pw@x.trycloudflare.com'],
    ['https://user@x.trycloudflare.com'],
    ['ftp://x.trycloudflare.com'],
    ['javascript:alert(1)'],
    ['data:text/html,hi'],
    [''],
    ['   '],
    ['https://192.168.1.5'],
    ['http://192.168.1.5:8090'],
    ['https://localhost.evil.io'],
    ['https://10.0.2.2.evil.io'],
    ['https://xn--trycloudflare-xyz.com'],
    ['https://x.trycloudflare.com:99999'],
    ['x.trycloudflare.com:443@evil.io'],
    ['https://evil.io\\@x.trycloudflare.com'],
    ['https://evil.io#.trycloudflare.com'],
    ['https://x_y.trycloudflare.com'],
    ['https://x.try cloudflare.com'],
  ])('%j', input => {
    const r = parseServerUrl(input);
    expect(r.ok).toBe(false);
    if (!r.ok) {
      expect(r.reason.length).toBeGreaterThan(5);
      expect(r.reason).toMatch(/\.$/);
    }
  });

  it('never echoes credentials in the reason', () => {
    const r = parseServerUrl('https://alice:s3cret@x.trycloudflare.com');
    expect(r.ok).toBe(false);
    if (!r.ok) {
      expect(r.reason).not.toContain('s3cret');
      expect(r.reason).not.toContain('alice');
    }
  });

  it('explains that http is only for the tunnel when the host is a tunnel', () => {
    const r = parseServerUrl('http://x.trycloudflare.com');
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.reason).toMatch(/https/);
  });
});
