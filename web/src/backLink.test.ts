import { beforeEach, describe, expect, it, vi } from 'vitest';
import { backLink, trackDepth } from './backLink';

// A fake window whose history records replaceState and back(), and lets the test fire hashchange.
function fakeWin(state: unknown = null) {
  const listeners: Array<() => void> = [];
  const history = {
    state,
    replaceState: vi.fn((s: unknown) => { history.state = s; }),
    back: vi.fn(),
  };
  const win = { history, addEventListener: (_t: string, fn: () => void) => listeners.push(fn) } as unknown as Window;
  const navigate = (newState: unknown = null) => { history.state = newState; listeners.forEach(fn => fn()); };
  return { win, history, navigate };
}
const click = (a: HTMLElement) => { const e = new MouseEvent('click', { cancelable: true }); a.dispatchEvent(e); return e; };

describe('back link', () => {
  beforeEach(() => { document.body.replaceChildren(); });

  it('is an arrow-only link named Back that points home', () => {
    const a = backLink(fakeWin().win);
    expect(a.tagName).toBe('A');
    expect(a.textContent).toBe('');
    expect(a.getAttribute('aria-label')).toBe('Back');
    expect(a.getAttribute('href')).toBe('#/');
    expect(a.classList.contains('back')).toBe(true);
  });

  it('goes home (follows the link) when the visitor entered on this page', () => {
    const { win, history } = fakeWin();
    trackDepth(win);
    const e = click(backLink(win));
    expect(e.defaultPrevented).toBe(false);
    expect(history.back).not.toHaveBeenCalled();
  });

  it('returns to the previous page after moving within the site', () => {
    const { win, history, navigate } = fakeWin();
    trackDepth(win);
    navigate(); // a new page: depth 1
    const e = click(backLink(win));
    expect(e.defaultPrevented).toBe(true);
    expect(history.back).toHaveBeenCalledOnce();
  });

  it('knows it is back at the entry page after the browser goes back', () => {
    const { win, history, navigate } = fakeWin();
    trackDepth(win);
    const entry = history.state;
    navigate();
    navigate(entry); // Back to the first entry, which keeps its depth 0
    expect(click(backLink(win)).defaultPrevented).toBe(false);
  });

  it('keeps counting across a reload (depth is stored in history.state)', () => {
    const { win, history } = fakeWin({ convertlyDepth: 2 });
    trackDepth(win);
    expect(history.replaceState).not.toHaveBeenCalled();
    expect(click(backLink(win)).defaultPrevented).toBe(true);
  });
});
