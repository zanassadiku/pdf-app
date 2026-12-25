/** Top bar behaviour: the glassy "scrolled" state once the page moves. A pure class toggle, so it is CSP-safe. */
export function initHeader(win: Window = window): () => void {
  const bar = win.document.querySelector<HTMLElement>('.hd');
  if (!bar) return () => {};
  const onScroll = () => bar.classList.toggle('scrolled', win.scrollY > 12);
  win.addEventListener('scroll', onScroll, { passive: true });
  onScroll();
  return () => win.removeEventListener('scroll', onScroll);
}
