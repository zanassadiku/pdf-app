import { beforeEach, describe, expect, it } from 'vitest';
import { applyTheme, currentTheme, nextTheme, toggleLabel } from './theme';

const win = (dark: boolean) => ({ matchMedia: () => ({ matches: dark }) }) as unknown as Window;

beforeEach(() => { delete document.documentElement.dataset.theme; localStorage.clear(); });

describe('theme', () => {
  it('follows the device setting until chosen', () => {
    expect(currentTheme(document, win(true))).toBe('dark');
    expect(currentTheme(document, win(false))).toBe('light');
  });
  it('an explicit data-theme wins over the device setting', () => {
    document.documentElement.dataset.theme = 'light';
    expect(currentTheme(document, win(true))).toBe('light');
  });
  it('applyTheme sets the attribute and remembers the choice', () => {
    applyTheme(document, 'dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(localStorage.getItem('theme')).toBe('dark');
  });
  it('toggles and labels the switch target', () => {
    expect(nextTheme('dark')).toBe('light');
    expect(nextTheme('light')).toBe('dark');
    expect(toggleLabel('dark')).toBe('Light ◑');
    expect(toggleLabel('light')).toBe('Dark ◐');
  });
});

import { toggleLabel as _toggleLabel } from './theme';
describe('toggleLabel accessible name', () => {
  it('starts with the visible word so the name matches the label (WCAG 2.5.3)', () => {
    expect(_toggleLabel('dark')).toMatch(/^Light\b/);
    expect(_toggleLabel('light')).toMatch(/^Dark\b/);
  });
});
