import { hashFor, parseHash } from './router';

const KEY = 'cv_return';

/** Only a hash the router recognises (and that is not a login/signup page) is ever kept or returned: no open redirect. */
export function safeReturn(raw: unknown): string {
  if (typeof raw !== 'string') return '#/';
  const route = parseHash(raw);
  if (route.name === 'notfound' || route.name === 'login' || route.name === 'signup') return '#/';
  return hashFor(route);
}

export function rememberReturn(hash: string): void {
  try { sessionStorage.setItem(KEY, safeReturn(hash)); } catch { /* storage unavailable: just go home later */ }
}

export function takeReturn(): string {
  try {
    const v = sessionStorage.getItem(KEY);
    sessionStorage.removeItem(KEY);
    return safeReturn(v);
  } catch { return '#/'; }
}
