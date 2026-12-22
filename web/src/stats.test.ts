import { describe, expect, it } from 'vitest';
import { formatCount, formatData, renderStatsBand, sinceLabel, type SiteStats } from './stats';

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
  it('labels the start month', () => {
    expect(sinceLabel(Date.UTC(2026, 11, 15) / 1000)).toBe('Counting since December 2026');
    expect(sinceLabel(null)).toBe('');
  });
});

describe('stats band', () => {
  it('shows the totals in one sentence', async () => {
    const el = await band({ files: 1234, bytes: 2 * 1024 ** 3, since: Date.UTC(2026, 11, 15) / 1000 });
    expect(el.hidden).toBe(false);
    expect(el.querySelector('.stats-line')!.textContent).toBe('1,234 files converted — 2.0 GB of data processed — and counting.');
    expect(el.querySelector('.stats-since')!.textContent).toBe('Counting since December 2026');
    expect([...el.querySelectorAll('strong')].map(s => s.textContent)).toEqual(['1,234', '2.0 GB']);
  });
  it('uses the singular for one file', async () => {
    const el = await band({ files: 1, bytes: 10, since: 0 });
    expect(el.querySelector('.stats-line')!.textContent).toContain('1 file converted');
  });
  it('stays hidden before anything has been converted', async () => {
    expect((await band({ files: 0, bytes: 0, since: null })).hidden).toBe(true);
  });
  it('stays hidden when the request fails', async () => {
    expect((await band(new Error('down'))).hidden).toBe(true);
  });
});
