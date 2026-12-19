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
  it('is true when focus is inside the container', () => {
    const a = document.createElement('a'); a.href = '#/x'; app.append(a); a.focus();
    expect(focusNeedsRestore(document, app)).toBe(true);
  });
  it('is false on body (initial load must not steal focus)', () => {
    expect(focusNeedsRestore(document, app)).toBe(false);
  });
  it('is true on the parked fallback only when told so', () => {
    main.setAttribute('tabindex', '-1'); main.focus();
    expect(focusNeedsRestore(document, app)).toBe(false);
    expect(focusNeedsRestore(document, app, main)).toBe(true);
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
