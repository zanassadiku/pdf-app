import { h } from './dom';
import { rememberReturn } from './returnTo';

/** Today's free conversions for a visitor who is not logged in; `limit` is null once logged in (no daily limit). */
export interface Quota { limit: number | null; used: number; remaining: number | null }

export async function fetchQuota(): Promise<Quota> {
  const res = await fetch('/api/quota', { cache: 'no-store' });
  if (!res.ok) throw new Error(`quota ${res.status}`);
  const b = (await res.json()) as Partial<Quota>;
  const limit = typeof b.limit === 'number' ? b.limit : null;
  const used = Number(b.used) || 0;
  return { limit, used, remaining: limit === null ? null : Math.max(0, limit - used) };
}

/**
 * "3 of 5 free conversions left today. Log in for unlimited" under the upload card.
 * Hidden for logged-in users (no limit) and when the request fails.
 */
export function quotaNote(load: () => Promise<Quota>): HTMLElement {
  const text = h('span', {});
  const login = h('a', { href: '#/login', onclick: () => rememberReturn('#/') }, 'Log in for unlimited');
  const note = h('p', { class: 'hquota', hidden: true }, text, ' ', login);
  load().then(q => {
    if (q.limit === null || q.remaining === null) return;
    text.textContent = q.remaining > 0
      ? `${q.remaining} of ${q.limit} free conversions left today.`
      : `You've used today's ${q.limit} free conversions.`;
    note.classList.toggle('out', q.remaining === 0);
    note.hidden = false;
  }, () => { /* no note */ });
  return note;
}
