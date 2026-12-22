import { describe, expect, it, vi } from 'vitest';
import { formatCount, formatData, renderStatsBand, type SiteStats } from './stats';

const flush = () => new Promise(r => setTimeout(r, 0));
const band = async (s: SiteStats | Error) => {
  const el = renderStatsBand(() => (s instanceof Error ? Promise.reject(s) : Promise.resolve(s)), { animate: false });
  document.body.replaceChildren(el);
  await flush();
  return el;
};

describe('stats formatting', () => {
  it('formats data sizes up to petabytes', () => {
    expect(formatData(0)).toBe('0 B');
    expect(formatData(1536)).toBe('1.5 KB');
    expect(formatData(5 * 1024 ** 3)).toBe('5.0 GB');
    expect(formatData(25 * 1024 ** 5)).toBe('25 PB');
  });
  it('groups thousands', () => { expect(formatCount(3348743433)).toBe('3,348,743,433'); });
});

describe('stats band', () => {
  it('shows the totals in one sentence', async () => {
    const el = await band({ files: 1234, bytes: 2 * 1024 ** 3, since: Date.UTC(2026, 11, 15) / 1000 });
    expect(el.hidden).toBe(false);
    expect(el.querySelector('.stats-line')!.textContent).toBe('1,234 files uploaded — 2.0 GB of data processed — and counting.');
    expect(el.textContent).not.toContain('Counting since');
    expect([...el.querySelectorAll('strong')].map(s => s.textContent)).toEqual(['1,234', '2.0 GB']);
  });
  it('uses the singular for one file', async () => {
    const el = await band({ files: 1, bytes: 10, since: 0 });
    expect(el.querySelector('.stats-line')!.textContent).toContain('1 file uploaded');
  });
  it('shows zero before the first upload', async () => {
    const el = await band({ files: 0, bytes: 0, since: null });
    expect(el.hidden).toBe(false);
    expect(el.querySelector('.stats-line')!.textContent).toBe('0 files uploaded — 0 B of data processed — and counting.');
  });
  it('stays hidden when the request fails', async () => {
    expect((await band(new Error('down'))).hidden).toBe(true);
  });

  it('picks up new uploads while the page is open, and stops once the band is gone', async () => {
    vi.useFakeTimers();
    const mm = window.matchMedia;
    window.matchMedia = ((q: string) => ({ matches: q.includes('reduce') })) as unknown as typeof window.matchMedia; // shows new totals at once
    try {
      let now: SiteStats = { files: 5, bytes: 500, since: 0 };
      const poll = vi.fn(() => Promise.resolve(now));
      const el = renderStatsBand(() => Promise.resolve(now), { animate: false, poll, everyMs: 1000 });
      document.body.replaceChildren(el);
      await vi.advanceTimersByTimeAsync(0);
      expect(el.querySelector('strong')!.textContent).toBe('5');
      now = { files: 6, bytes: 600, since: 0 };
      await vi.advanceTimersByTimeAsync(1000);
      expect(el.querySelector('strong')!.textContent).toBe('6');
      now = { files: 2, bytes: 1, since: 0 }; // never counts down
      await vi.advanceTimersByTimeAsync(1000);
      expect(el.querySelector('strong')!.textContent).toBe('6');
      el.remove();
      const calls = poll.mock.calls.length;
      await vi.advanceTimersByTimeAsync(5000);
      expect(poll.mock.calls.length).toBe(calls);
    } finally {
      window.matchMedia = mm;
      vi.useRealTimers();
    }
  });
});
