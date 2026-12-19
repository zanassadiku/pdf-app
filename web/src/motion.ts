/** Restart a CSS animation class on an element. Disabled globally by prefers-reduced-motion in the CSS. */
export function play(el: HTMLElement, cls: string): void {
  el.classList.remove(cls);
  void el.offsetWidth; // force reflow so the animation restarts
  el.classList.add(cls);
}

/** Move the progress line, fill the target tile and update the percentage; CSS transitions animate it. */
export function setProgress(root: HTMLElement, percent: number): void {
  const p = Math.max(0, Math.min(100, Math.round(percent)));
  root.querySelector<HTMLElement>('.fill')?.style.setProperty('--p', String(p / 100));
  root.querySelector<HTMLElement>('.scene')?.style.setProperty('--p', String(p / 100));
  root.querySelector<HTMLElement>('.bar')?.setAttribute('aria-valuenow', String(p));
  const pct = root.querySelector<HTMLElement>('.pct');
  if (pct) pct.textContent = `${p}%`;
}
