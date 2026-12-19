import { beforeEach, describe, expect, it } from 'vitest';
import { focusHeading, focusNeedsRestore } from './focus';

let main: HTMLElement, app: HTMLElement, other: HTMLButtonElement;
beforeEach(() => {
  document.body.replaceChildren();
  main = document.createElement('main'); app = document.createElement('div');
  other = document.createElement('button');
  main.append(app); document.body.append(other, main);
});

describe('focusNeedsRestore', () => {
  it('is true when focus is on body or inside the container', () => {
    expect(focusNeedsRestore(document, app)).toBe(true);
    const a = document.createElement('a'); a.href = '#/x'; app.append(a); a.focus();
    expect(focusNeedsRestore(document, app)).toBe(true);
  });
  it('is false when focus is elsewhere', () => {
    other.focus();
    expect(focusNeedsRestore(document, app)).toBe(false);
  });
});

describe('focusHeading', () => {
  it('focuses the h1 when present', () => {
    const h1 = document.createElement('h1'); app.append(h1);
    focusHeading(app, main);
    expect(document.activeElement).toBe(h1);
  });
  it('falls back to main', () => {
    focusHeading(app, main);
    expect(document.activeElement).toBe(main);
  });
});
