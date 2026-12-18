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

const light = { paper: '#FBF4F1', ink: '#3B1B2B', berry: '#8E2F5C', mute: '#7A5A68', onBerry: '#FFFFFF' };
const dark = { paper: '#2A141F', ink: '#F3E4E4', berry: '#E39BB8', mute: '#BFA0AD', onBerry: '#2A141F' };

describe.each([['light', light], ['dark', dark]] as const)('%s theme contrast (WCAG AA, 4.5:1)', (_name, t) => {
  it.each([
    ['ink on paper', t.ink, t.paper],
    ['muted text on paper', t.mute, t.paper],
    ['accent text on paper', t.berry, t.paper],
    ['button text on accent', t.onBerry, t.berry],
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
    for (const n of ['paper', 'mute']) {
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
