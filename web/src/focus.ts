/**
 * True when focus sits inside `container` (about to be replaced), or on `parked`
 * (the fallback we moved focus to while the real heading was still loading).
 * Focus on <body> is deliberately NOT restored, so first load never steals focus.
 */
export function focusNeedsRestore(doc: Document, container: HTMLElement, parked: HTMLElement | null = null): boolean {
  const a = doc.activeElement;
  if (!a || a === doc.body) return false;
  return container.contains(a) || a === parked;
}

/** Move focus to the first h1 in `container` (made focusable), else to `fallback`. Returns true when a heading got it. */
export function focusHeading(container: HTMLElement, fallback: HTMLElement): boolean {
  const heading = container.querySelector<HTMLElement>('h1');
  const target = heading ?? fallback;
  if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
  target.focus({ preventScroll: true });
  return !!heading;
}
