import { ApiError, MSG, messageFor } from './api';

export interface User { id: number; email: string; name?: string }

/** What the header shows: the first name, or (for accounts made before names) the part of the email before the @. */
export const shortName = (u: User) => (u.name ?? '').trim().split(/\s+/)[0] || u.email.split('@')[0];
export interface Limits { max_upload_mb: number; retention_hours: number; rate_per_minute: number }
export interface Me { user: User | null; limits: Limits }
export interface HistoryJob { id: string; name: string; kind: string; status: string; created_at: number; expires_at: number }

export const ANON_ME: Me = { user: null, limits: { max_upload_mb: 200, retention_hours: 1, rate_per_minute: 30 } };

/** Plain-string server details are shown as they are, including lockout messages (429). */
function messageOf(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (status === 429 && typeof detail === 'string' && detail) return detail;
  return messageFor(status, body);
}

async function call<T>(method: string, url: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      credentials: 'same-origin',
      signal,
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, MSG.network);
  }
  if (res.status === 204) return undefined as T;
  let parsed: unknown = null;
  try { parsed = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) throw new ApiError(res.status, messageOf(res.status, parsed));
  return parsed as T;
}

/** How long startup waits for the session check before treating the visitor as anonymous. */
export const ME_TIMEOUT_MS = 3000;

function isMe(v: unknown): v is Me {
  if (typeof v !== 'object' || v === null) return false;
  const { user, limits } = v as { user?: unknown; limits?: unknown };
  if (typeof limits !== 'object' || limits === null) return false;
  const l = limits as Record<string, unknown>;
  if (typeof l.max_upload_mb !== 'number' || typeof l.retention_hours !== 'number' || typeof l.rate_per_minute !== 'number') return false;
  if (user === null) return true;
  const u = user as { id?: unknown; email?: unknown; name?: unknown } | undefined;
  return typeof u === 'object' && typeof u.id === 'number' && typeof u.email === 'string' && (u.name === undefined || typeof u.name === 'string');
}

/** Never rejects and never hangs: any failure, bad shape or timeout yields the anonymous session. */
export async function fetchMe(): Promise<Me> {
  const ctl = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<Me>(resolve => { timer = setTimeout(() => { ctl.abort(); resolve(ANON_ME); }, ME_TIMEOUT_MS); });
  const request = call<unknown>('GET', '/api/auth/me', undefined, ctl.signal).then(v => (isMe(v) ? v : ANON_ME), () => ANON_ME);
  try { return await Promise.race([request, timeout]); } finally { clearTimeout(timer); }
}
export const signup = async (email: string, password: string, name: string) => (await call<{ user: User }>('POST', '/api/auth/signup', { name, email, password })).user;
export const login = async (email: string, password: string) => (await call<{ user: User }>('POST', '/api/auth/login', { email, password })).user;
export const forgotPassword = async (email: string) => { await call<{ ok: true }>('POST', '/api/auth/forgot', { email }); };
export const resetPassword = async (token: string, password: string) => (await call<{ user: User }>('POST', '/api/auth/reset', { token, password })).user;
export const logout = () => call<void>('POST', '/api/auth/logout');
export const updateName = async (name: string) => (await call<{ user: User }>('PATCH', '/api/auth/account', { name })).user;
export const deleteAccount = (password: string) => call<void>('DELETE', '/api/auth/account', { password });
export const fetchHistory = async () => (await call<{ jobs: HistoryJob[] }>('GET', '/api/me/jobs')).jobs;
export const deleteJob = (id: string) => call<void>('DELETE', `/api/me/jobs/${encodeURIComponent(id)}`);
