import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const lum = (hex: string) => {
  const c = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0]! + 0.7152 * c[1]! + 0.0722 * c[2]!;
};
const ratio = (a: string, b: string) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
};

const light = { paper: '#F8FAFC', ink: '#0F172A', ink2: '#334155', berry: '#5B21B6', berry2: '#4C1D95', mute: '#475569', onBerry: '#FFFFFF', card: '#FFFFFF' };
const dark = { paper: '#0B0F14', ink: '#E6EDF3', ink2: '#C9D1D9', berry: '#A78BFA', berry2: '#C4B5FD', mute: '#8B949E', onBerry: '#0B0F14', card: '#161B22' };

describe.each([['light', light], ['dark', dark]] as const)('%s theme contrast (WCAG AA, 4.5:1)', (_name, t) => {
  it.each([
    ['ink on paper', t.ink, t.paper],
    ['muted text on paper', t.mute, t.paper],
    ['accent text on paper', t.berry, t.paper],
    ['button text on accent', t.onBerry, t.berry],
    ['button text on the accent gradient end', t.onBerry, t.berry2],
    ['secondary text on paper', t.ink2, t.paper],
    ['ink on the solid card fallback', t.ink, t.card],
    ['muted text on the solid card fallback', t.mute, t.card],
    ['accent text on the solid card fallback', t.berry, t.card],
  ])('%s', (_label, fg, bg) => {
    expect(ratio(fg, bg)).toBeGreaterThanOrEqual(4.5);
  });
});

it('styles.css contains exactly these tokens', () => {
  const css = readFileSync('public/styles.css', 'utf8').toUpperCase();
  for (const hex of [...Object.values(light), ...Object.values(dark)]) expect(css).toContain(hex.toUpperCase());
});

// Non-text contrast (WCAG 1.4.11, 3:1): control borders must be visible against the page, in both themes.
// Tokens are parsed from styles.css so the test cannot drift from the real values.
const css = readFileSync('public/styles.css', 'utf8');
const tokens = (name: string) => [...css.matchAll(new RegExp(`--${name}:\\s*(#[0-9A-Fa-f]{6})`, 'g'))].map(m => m[1]!);

describe('control borders (WCAG 1.4.11, 3:1)', () => {
  it('the same dark tokens apply under the media query and the data-theme override', () => {
    for (const n of ['paper', 'mute', 'ink-2', 'berry-2', 'card', 'blob-1', 'blob-2', 'blob-3']) {
      const [, a, b] = tokens(n);
      expect(a?.toUpperCase()).toBe(b?.toUpperCase());
    }
  });
  it.each([['light', 0], ['dark', 1]] as const)('%s: --mute border on --paper', (_n, i) => {
    expect(ratio(tokens('mute')[i]!, tokens('paper')[i]!)).toBeGreaterThanOrEqual(3);
  });
  it('inputs, selects and unselected format buttons use --mute for their border, not --line', () => {
    expect(css).toMatch(/button\.fmt \{[^}]*border: 1px solid var\(--mute\)/);
    expect(css).toMatch(/\.opt select \{[^}]*border: 1px solid var\(--mute\)/);
  });
});

// The aurora blobs drift behind the page. Text set straight on the background (hero, footer) uses --ink-2 and
// must stay readable even where a blob is at full strength; text inside glass cards (62% card over the page)
// must stay readable over the strongest blob too.
const hex = (c: number[]) => '#' + c.map(v => Math.round(v).toString(16).padStart(2, '0')).join('');
const mix = (a: string, b: string, wa: number) =>
  hex([1, 3, 5].map(i => parseInt(a.slice(i, i + 2), 16) * wa + parseInt(b.slice(i, i + 2), 16) * (1 - wa)));
const GLASS = 0.62;

describe('text over the aurora background', () => {
  it('glass cards really use the tested opacity', () => {
    expect(css).toContain(`var(--card) ${GLASS * 100}%`);
  });
  it.each([['light', 0], ['dark', 1]] as const)('%s: --ink-2 on every blob, --mute and --ink on glass over every blob', (_n, i) => {
    for (const b of ['blob-1', 'blob-2', 'blob-3']) {
      const blob = tokens(b)[i]!;
      expect(ratio(tokens('ink-2')[i]!, blob)).toBeGreaterThanOrEqual(4.5);
      const glass = mix(tokens('card')[i]!, blob, GLASS);
      expect(ratio(tokens('mute')[i]!, glass)).toBeGreaterThanOrEqual(4.5);
      expect(ratio(tokens('ink')[i]!, glass)).toBeGreaterThanOrEqual(4.5);
      expect(ratio(tokens('berry')[i]!, glass)).toBeGreaterThanOrEqual(4.5);
    }
  });
});
