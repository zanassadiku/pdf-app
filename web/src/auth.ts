import { ApiError, MSG, messageFor } from './api';

export interface User { id: number; email: string }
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

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      credentials: 'same-origin',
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

export const fetchMe = () => call<Me>('GET', '/api/auth/me');
export const signup = async (email: string, password: string) => (await call<{ user: User }>('POST', '/api/auth/signup', { email, password })).user;
export const login = async (email: string, password: string) => (await call<{ user: User }>('POST', '/api/auth/login', { email, password })).user;
export const logout = () => call<void>('POST', '/api/auth/logout');
export const deleteAccount = (password: string) => call<void>('DELETE', '/api/auth/account', { password });
export const fetchHistory = async () => (await call<{ jobs: HistoryJob[] }>('GET', '/api/me/jobs')).jobs;
export const deleteJob = (id: string) => call<void>('DELETE', `/api/me/jobs/${encodeURIComponent(id)}`);
