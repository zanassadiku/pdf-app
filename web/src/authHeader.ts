import type { Me } from './auth';
import { h } from './dom';
import { rememberReturn } from './returnTo';

/** Header control: a Log in link, or the user's email with a small menu. Returns a cleanup function. */
export function renderAccountControl(host: HTMLElement, me: Me, onLogout: () => void): () => void {
  host.replaceChildren();
  if (!me.user) {
    host.append(h('a', { class: 'btn ghost sm', href: '#/login', onclick: () => rememberReturn(window.location.hash) }, 'Log in'));
    return () => host.replaceChildren();
  }
  const menu = h('div', { class: 'acct-menu', id: 'acct-menu', hidden: true },
    h('a', { href: '#/account' }, 'My account'),
    h('button', { type: 'button', class: 'acct-out', onclick: () => { close(); onLogout(); } }, 'Log out'));
  const btn = h('button', { type: 'button', class: 'link acct-btn', 'aria-haspopup': 'true', 'aria-expanded': 'false', 'aria-controls': 'acct-menu' }, me.user.email);
  const open = () => { menu.hidden = false; btn.setAttribute('aria-expanded', 'true'); };
  function close() { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); }
  btn.addEventListener('click', e => { e.stopPropagation(); if (menu.hidden) open(); else close(); });
  const onDoc = (e: Event) => { if (!host.contains(e.target as Node)) close(); };
  const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close(); };
  document.addEventListener('click', onDoc);
  document.addEventListener('keydown', onKey);
  menu.addEventListener('click', e => { if ((e.target as HTMLElement).tagName === 'A') close(); });
  host.append(btn, menu);
  return () => {
    document.removeEventListener('click', onDoc);
    document.removeEventListener('keydown', onKey);
    host.replaceChildren();
  };
}
