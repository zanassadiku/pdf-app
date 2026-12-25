interface Fn { href: string; title: string; blurb: string }
/** What each header link offers, shown in its hover dropdown. Keys are the link hrefs. */
export const MENUS: Record<string, Fn[]> = {
  '#/convert': [
    { href: '#/convert', title: 'Convert any file', blurb: 'Documents, images, audio, video and data' },
  ],
  '#/how': [
    { href: '#/how', title: 'How it works', blurb: 'Three steps, no install' },
    { href: '#/signup', title: 'Free account', blurb: 'History and files kept 24 hours' },
  ],
};

/** Top bar behaviour: glassy "scrolled" state and the active nav link. Pure class toggles, so it is CSP-safe. */
export function initHeader(win: Window = window): () => void {
  const doc = win.document;
  const bar = doc.querySelector<HTMLElement>('.hd');
  if (!bar) return () => {};
  const links = Array.from(doc.querySelectorAll<HTMLAnchorElement>('.nav a'));

  // A glassy pill slides to whichever link is hovered or focused (position set through CSS variables, never inline styles).
  const nav = doc.querySelector<HTMLElement>('.nav');
  const pill = (() => {
    if (!nav) return null;
    const el = doc.createElement('span');
    el.className = 'nav-pill';
    el.setAttribute('aria-hidden', 'true');
    nav.prepend(el);
    return el;
  })();
  // Dropdown: one glass card that follows the pill and lists the functions of the hovered link.
  const drop = (() => {
    if (!nav) return null;
    const el = doc.createElement('div');
    el.className = 'nav-drop';
    nav.append(el);
    return el;
  })();
  const fill = (a: HTMLElement) => {
    if (!drop) return;
    const items = MENUS[a.getAttribute('href') ?? ''] ?? [];
    drop.replaceChildren(...items.map(f => {
      const link = doc.createElement('a');
      link.href = f.href;
      const t = doc.createElement('strong'); t.textContent = f.title;
      const b = doc.createElement('span'); b.textContent = f.blurb;
      link.append(t, b);
      return link;
    }));
  };
  const moveTo = (a: HTMLElement) => {
    if (!nav) return;
    fill(a);
    nav.style.setProperty('--pill-x', `${a.offsetLeft}px`);
    nav.style.setProperty('--pill-w', `${a.offsetWidth}px`);
    nav.classList.add('hovering');
  };
  const leave = () => nav?.classList.remove('hovering');
  const onFocusOut = (e: FocusEvent) => { if (!nav?.contains(e.relatedTarget as Node | null)) leave(); };
  const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') leave(); };
  const enter = (e: Event) => moveTo(e.currentTarget as HTMLElement);
  for (const a of links) { a.addEventListener('mouseenter', enter); a.addEventListener('focus', enter); a.addEventListener('blur', onFocusOut as EventListener); }
  nav?.addEventListener('mouseleave', leave);
  nav?.addEventListener('focusout', onFocusOut);
  nav?.addEventListener('keydown', onKey);

  const onScroll = () => bar.classList.toggle('scrolled', win.scrollY > 12);
  const onHash = () => {
    const hash = win.location.hash === '' || win.location.hash === '#' ? '#/' : win.location.hash;
    for (const a of links) {
      if (a.getAttribute('href') === hash) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    }
  };

  win.addEventListener('scroll', onScroll, { passive: true });
  win.addEventListener('hashchange', onHash);
  onScroll();
  onHash();
  return () => {
    win.removeEventListener('scroll', onScroll);
    win.removeEventListener('hashchange', onHash);
    for (const a of links) { a.removeEventListener('mouseenter', enter); a.removeEventListener('focus', enter); a.removeEventListener('blur', onFocusOut as EventListener); }
    nav?.removeEventListener('mouseleave', leave);
    nav?.removeEventListener('focusout', onFocusOut);
    nav?.removeEventListener('keydown', onKey);
    drop?.remove();
    pill?.remove();
  };
}
