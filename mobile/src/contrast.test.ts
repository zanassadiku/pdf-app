import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// Same checks as web/src/contrast.test.ts, against the launcher's own copy of the Rose Gold tokens.
const lum = (hex: string) => {
  const c = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0]! + 0.7152 * c[1]! + 0.0722 * c[2]!;
};
const ratio = (a: string, b: string) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
};
const hex = (c: number[]) => '#' + c.map(v => Math.round(v).toString(16).padStart(2, '0')).join('');
const mix = (a: string, b: string, wa: number) =>
  hex([1, 3, 5].map(i => parseInt(a.slice(i, i + 2), 16) * wa + parseInt(b.slice(i, i + 2), 16) * (1 - wa)));

const css = readFileSync('www/launcher.css', 'utf8');
/** Token values in file order: [light, dark]. */
const tok = (name: string) => [...css.matchAll(new RegExp(`--${name}:\\s*(#[0-9A-Fa-f]{6})`, 'g'))].map(m => m[1]!);
const GLASS = 0.62;

describe('launcher.css tokens', () => {
  it('copies the web UI Rose Gold values (light then dark)', () => {
    expect(tok('paper')).toEqual(['#FBF4F1', '#2A141F']);
    expect(tok('ink')).toEqual(['#3B1B2B', '#F3E4E4']);
    expect(tok('ink-2')).toEqual(['#5A2E43', '#E2C9CF']);
    expect(tok('berry')).toEqual(['#8E2F5C', '#E39BB8']);
    expect(tok('berry-2')).toEqual(['#B4485F', '#F2B8A0']);
    expect(tok('mute')).toEqual(['#7A5A68', '#BFA0AD']);
    expect(tok('on-berry')).toEqual(['#FFFFFF', '#2A141F']);
    expect(tok('card')).toEqual(['#FFFFFF', '#3B1E2C']);
    expect(css).toMatch(/@media \(prefers-color-scheme: dark\)/);
  });

  it.each([['light', 0], ['dark', 1]] as const)('%s: text contrast 4.5:1, control borders 3:1', (_n, i) => {
    const t = (n: string) => tok(n)[i]!;
    expect(ratio(t('ink'), t('paper'))).toBeGreaterThanOrEqual(4.5);
    expect(ratio(t('ink-2'), t('paper'))).toBeGreaterThanOrEqual(4.5);
    expect(ratio(t('on-berry'), t('berry'))).toBeGreaterThanOrEqual(4.5);
    expect(ratio(t('on-berry'), t('berry-2'))).toBeGreaterThanOrEqual(4.5);
    expect(ratio(t('mute'), t('paper'))).toBeGreaterThanOrEqual(3);
    for (const b of ['blob-1', 'blob-2', 'blob-3']) {
      const glass = mix(t('card'), t(b), GLASS);
      for (const fg of ['ink', 'ink-2', 'mute', 'berry']) expect(ratio(t(fg), glass)).toBeGreaterThanOrEqual(4.5);
      expect(ratio(t('mute'), glass)).toBeGreaterThanOrEqual(3);
      expect(ratio(t('ink-2'), t(b))).toBeGreaterThanOrEqual(4.5);
    }
  });

  it('the card really uses the tested glass opacity and controls use --mute borders', () => {
    expect(css).toContain(`var(--card) ${GLASS * 100}%`);
    expect(css).toMatch(/\.field input \{[^}]*border: 1px solid var\(--mute\)/);
    expect(css).toMatch(/\.btn\.ghost \{[^}]*border-color: var\(--mute\)/);
  });

  it('touch targets are at least 44px and reduced motion is respected', () => {
    expect(css).toMatch(/\.btn \{[^}]*min-height: 48px/);
    expect(css).toMatch(/\.field input \{[^}]*min-height: 48px/);
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\) \{[^}]*animation: none !important/);
  });
});
