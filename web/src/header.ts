interface Fn { href: string; title: string; blurb: string }
/** What each header link offers, shown in its hover dropdown. Keys are the link hrefs. */
export const MENUS: Record<string, Fn[]> = {
  '#/convert': [
    { href: '#/convert', title: 'Convert any file', blurb: 'Documents, images, audio and video' },
    { href: '#/t/images-to-pdf', title: 'Images to PDF', blurb: 'Turn pictures into one PDF' },
    { href: '#/t/html-to-pdf', title: 'HTML to PDF', blurb: 'Save a web page as a PDF' },
  ],
  '#/t/merge': [
    { href: '#/t/merge', title: 'Merge PDF', blurb: 'Combine files in the order you pick' },
    { href: '#/t/organize', title: 'Organize pages', blurb: 'Reorder, delete and rotate pages' },
    { href: '#/t/rotate', title: 'Rotate PDF', blurb: 'Turn pages the right way up' },
  ],
  '#/t/split': [
    { href: '#/t/split', title: 'Split PDF', blurb: 'Cut a PDF into several files' },
    { href: '#/t/extract-pages', title: 'Extract pages', blurb: 'Keep only the pages you need' },
    { href: '#/t/remove-pages', title: 'Remove pages', blurb: 'Drop the pages you do not want' },
  ],
  '#/t/compress': [
    { href: '#/t/compress', title: 'Compress PDF', blurb: 'Make big files small' },
    { href: '#/t/repair', title: 'Repair PDF', blurb: 'Fix a damaged file' },
    { href: '#/t/protect', title: 'Protect PDF', blurb: 'Lock it with a password' },
  ],
  '#/t/ocr': [
    { href: '#/t/ocr', title: 'OCR', blurb: 'Make scanned PDFs searchable' },
    { href: '#/t/pdf-to-images', title: 'PDF to images', blurb: 'Every page as a picture' },
    { href: '#/t/watermark', title: 'Watermark', blurb: 'Stamp text on every page' },
  ],
  '#/how': [
    { href: '#/how', title: 'How it works', blurb: 'Three steps, no install' },
    { href: '#/convert', title: 'Start converting', blurb: 'Drop a file and pick a format' },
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
