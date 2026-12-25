import { h } from './dom';

// How many in-app pages deep this history entry is (0 = where the visitor entered the site).
// Kept in history.state so it survives reloads and is right again after Back/Forward.
type Depth = { convertlyDepth: number };
const depthOf = (win: Window) => ((win.history.state as Depth | null)?.convertlyDepth ?? 0);

/** Number each history entry as the visitor moves between pages, so Back knows whether it can stay on the site. */
export function trackDepth(win: Window): void {
  let last = depthOf(win);
  const stamp = () => {
    const s = win.history.state as Depth | null;
    if (typeof s?.convertlyDepth === 'number') { last = s.convertlyDepth; return; } // Back/Forward to a known entry
    last += 1; // a new entry: one deeper than the page it came from
    win.history.replaceState({ ...(s ?? {}), convertlyDepth: last }, '');
  };
  if (typeof (win.history.state as Depth | null)?.convertlyDepth !== 'number') win.history.replaceState({ convertlyDepth: 0 }, '');
  win.addEventListener('hashchange', stamp);
}

/** "←" (named "Back" for screen readers): returns to the previous page on the site, or to the home page when the visitor came straight here. */
export function backLink(win: Window = window): HTMLAnchorElement {
  const a = h('a', { class: 'back', href: '#/', 'aria-label': 'Back', title: 'Back' }) as HTMLAnchorElement;
  wireBack(a, win);
  return a;
}

export function wireBack(a: HTMLElement, win: Window = window): void {
  a.addEventListener('click', e => {
    if (depthOf(win) > 0) { e.preventDefault(); win.history.back(); }
  });
}
