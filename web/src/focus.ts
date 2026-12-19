/** True when focus was lost to <body> or sits inside `container` (about to be replaced). */
export function focusNeedsRestore(doc: Document, container: HTMLElement): boolean {
  const a = doc.activeElement;
  return !a || a === doc.body || container.contains(a);
}

/** Move focus to the first h1 in `container` (made programmatically focusable), else to `fallback`. */
export function focusHeading(container: HTMLElement, fallback: HTMLElement): void {
  const target = container.querySelector<HTMLElement>('h1') ?? fallback;
  if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
  target.focus({ preventScroll: true });
}
