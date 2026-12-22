import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, MSG } from './api';
import { deleteJob, fetchHistory, fetchMe, login, logout, signup } from './auth';

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
afterEach(() => vi.unstubAllGlobals());

describe('auth client', () => {
  it('fetchMe returns the parsed body', async () => {
    const me = { user: null, limits: { max_upload_mb: 200, retention_hours: 1, rate_per_minute: 30 } };
    vi.stubGlobal('fetch', vi.fn(async () => json(200, me)));
    expect(await fetchMe()).toEqual(me);
  });

  it('login posts JSON and returns the user', async () => {
    const f = vi.fn(async () => json(200, { user: { id: 1, email: 'a@b.co' } }));
    vi.stubGlobal('fetch', f);
    expect(await login('a@b.co', 'pw')).toEqual({ id: 1, email: 'a@b.co' });
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('/api/auth/login');
    expect(init.method).toBe('POST');
    expect(init.body).toBe(JSON.stringify({ email: 'a@b.co', password: 'pw' }));
  });

  it('shows the server sentence for a wrong password and for a lockout', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(401, { detail: 'Wrong email or password.' })));
    await expect(login('a@b.co', 'x')).rejects.toMatchObject({ status: 401, message: 'Wrong email or password.' });
    vi.stubGlobal('fetch', vi.fn(async () => json(429, { detail: 'Too many attempts. Try again later.' })));
    await expect(login('a@b.co', 'x')).rejects.toMatchObject({ status: 429, message: 'Too many attempts. Try again later.' });
  });

  it('maps a network failure to the standard message', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('x'); }));
    await expect(signup('a@b.co', 'pw')).rejects.toEqual(new ApiError(0, MSG.network));
  });

  it('logout and deleteJob accept 204', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 204 })));
    await expect(logout()).resolves.toBeUndefined();
    await expect(deleteJob('a'.repeat(32))).resolves.toBeUndefined();
  });

  it('fetchHistory unwraps the jobs list', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json(200, { jobs: [{ id: 'a', name: 'n', kind: 'k', status: 'done', created_at: 1, expires_at: 2 }] })));
    expect((await fetchHistory())[0]!.name).toBe('n');
  });
});
