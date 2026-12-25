// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from './api';
import { ANON_ME, type HistoryJob } from './auth';
import { renderAccountPage, renderAuthPage, renderForgotPage, renderResetPage, when, type AuthPageDeps } from './authPages';

const flush = () => new Promise(r => setTimeout(r, 0));
const meIn = { user: { id: 1, email: 'zana@example.com' }, limits: { max_upload_mb: 400, retention_hours: 24, rate_per_minute: 60 } };
const job = (over: Partial<HistoryJob> = {}): HistoryJob => ({ id: 'a'.repeat(32), name: 'a.csv', kind: 'CSV to JSON', status: 'done', created_at: 1_700_000_000, expires_at: 1_700_086_400, ...over });

function deps(over: Partial<AuthPageDeps['api']> = {}, me = ANON_ME): AuthPageDeps {
  return {
    me,
    finish: vi.fn(),
    api: {
      login: vi.fn(async () => ({})), signup: vi.fn(async () => ({})), updateName: vi.fn(async () => ({})), logout: vi.fn(async () => undefined),
      deleteAccount: vi.fn(async () => undefined), fetchHistory: vi.fn(async () => [job()]), deleteJob: vi.fn(async () => undefined),
      forgotPassword: vi.fn(async () => undefined), resetPassword: vi.fn(async () => ({})), ...over,
    },
  };
}
const fill = (root: HTMLElement, email: string, pw: string, name = 'Zana Sadiku') => {
  const nm = root.querySelector('input[autocomplete="name"]') as HTMLInputElement | null;
  if (nm) nm.value = name;
  (root.querySelector('input[type="email"]') as HTMLInputElement).value = email;
  (root.querySelector('input[type="password"]') as HTMLInputElement).value = pw;
};
const submit = (root: HTMLElement) => root.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
beforeEach(() => { document.body.replaceChildren(); sessionStorage.clear(); });

describe('login page', () => {
  it('has labelled fields, the right autocomplete values and a link to signup', () => {
    const root = renderAuthPage('login', deps());
    expect(root.querySelector('h1')!.textContent).toBe('Log in');
    expect(root.querySelector('input[type="email"]')!.getAttribute('autocomplete')).toBe('email');
    expect(root.querySelector('input[type="password"]')!.getAttribute('autocomplete')).toBe('current-password');
    expect(root.querySelectorAll('label').length).toBe(2);
    expect(root.querySelector('a[href="#/signup"]')).not.toBeNull();
  });

  it('links to the forgot-password page', () => {
    expect(renderAuthPage('login', deps()).querySelector('a[href="#/forgot"]')!.textContent).toBe('Forgot password?');
  });

  it('logs in and finishes on the home page', async () => {
    const d = deps();
    const root = renderAuthPage('login', d);
    fill(root, 'a@b.co', 'secret123');
    submit(root);
    await flush();
    expect(d.api.login).toHaveBeenCalledWith('a@b.co', 'secret123');
    expect(d.finish).toHaveBeenCalledWith('#/');
  });

  it('returns to the remembered app page after login, and never to an arbitrary hash', async () => {
    sessionStorage.setItem('cv_return', '#/account');
    const d = deps();
    const root = renderAuthPage('login', d);
    fill(root, 'a@b.co', 'secret123');
    submit(root);
    await flush();
    expect(d.finish).toHaveBeenCalledWith('#/account');
    for (const evil of ['//evil.example', 'https://evil.example', 'javascript:alert(1)', '#/login', '#/forgot', '#/reset/abcdefghijklmnop', '#/nope', '#/t/a b']) {
      sessionStorage.setItem('cv_return', evil);
      const d2 = deps();
      const r2 = renderAuthPage('login', d2);
      fill(r2, 'a@b.co', 'secret123');
      submit(r2);
      await flush();
      expect(d2.finish).toHaveBeenCalledWith('#/');
    }
  });

  it('moves focus to the alert on a form error', async () => {
    const d = deps({ login: vi.fn(async () => { throw new ApiError(401, 'Wrong email or password.'); }) });
    const root = renderAuthPage('login', d);
    document.body.append(root);
    submit(root);
    expect(document.activeElement).toBe(root.querySelector('[role="alert"]'));
    document.activeElement && (document.activeElement as HTMLElement).blur();
    fill(root, 'a@b.co', 'secret123');
    submit(root);
    await flush();
    expect(document.activeElement).toBe(root.querySelector('[role="alert"]'));
  });

  it('shows the server error in an alert, keeps the user on the page and re-enables the button', async () => {
    const d = deps({ login: vi.fn(async () => { throw new ApiError(401, 'Wrong email or password.'); }) });
    const root = renderAuthPage('login', d);
    fill(root, 'a@b.co', 'secret123');
    submit(root);
    await flush();
    expect(root.querySelector('[role="alert"]')!.textContent).toBe('Wrong email or password.');
    expect(d.finish).not.toHaveBeenCalled();
    expect((root.querySelector('button[type="submit"]') as HTMLButtonElement).disabled).toBe(false);
  });

  it('says when the email has no account, and carries it over to sign-up', async () => {
    const d = deps({ login: vi.fn(async () => { throw new ApiError(404, "There's no account with this email."); }) });
    const root = renderAuthPage('login', d);
    document.body.replaceChildren(root);
    fill(root, 'new@b.co', 'secret123');
    submit(root);
    await flush();
    const alert = root.querySelector('[role="alert"]')!;
    expect(alert.querySelector('strong')!.textContent).toBe('No account found');
    expect(alert.textContent).toContain("There's no account for new@b.co.");
    expect(document.activeElement).toBe(alert);
    const create = alert.querySelector('a')!;
    expect(create.getAttribute('href')).toBe('#/signup');
    create.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    const signupPage = renderAuthPage('signup', deps());
    expect((signupPage.querySelector('input[type="email"]') as HTMLInputElement).value).toBe('new@b.co');
    expect((renderAuthPage('signup', deps()).querySelector('input[type="email"]') as HTMLInputElement).value).toBe(''); // used once
  });

  it('does not call the server for an empty form', async () => {
    const d = deps();
    const root = renderAuthPage('login', d);
    submit(root);
    await flush();
    expect(d.api.login).not.toHaveBeenCalled();
    expect(root.querySelector('[role="alert"]')!.textContent).not.toBe('');
  });
});

describe('signup page', () => {
  it('asks for a full name first and requires it', async () => {
    const d = deps();
    const root = renderAuthPage('signup', d);
    const labels = [...root.querySelectorAll('form label')].map(l => l.textContent);
    expect(labels).toEqual(['Full name', 'Email', 'Password']);
    fill(root, 'a@b.co', 'longenough1', '   ');
    submit(root);
    await flush();
    expect(d.api.signup).not.toHaveBeenCalled();
    expect(root.querySelector('[role="alert"]')!.textContent).toBe('Enter your name (up to 60 characters).');
  });

  it('uses new-password, rejects a short password locally and has no forgot link', async () => {
    const d = deps();
    const root = renderAuthPage('signup', d);
    expect(root.textContent).not.toContain('no password reset');
    expect(root.querySelector('a[href="#/forgot"]')).toBeNull();
    expect(root.querySelector('input[type="password"]')!.getAttribute('autocomplete')).toBe('new-password');
    fill(root, 'a@b.co', 'short');
    submit(root);
    await flush();
    expect(d.api.signup).not.toHaveBeenCalled();
    expect(root.querySelector('[role="alert"]')!.textContent).toContain('8');
  });

  it('signs up and finishes', async () => {
    const d = deps();
    const root = renderAuthPage('signup', d);
    fill(root, 'a@b.co', 'longenough1');
    submit(root);
    await flush();
    expect(d.api.signup).toHaveBeenCalledWith('a@b.co', 'longenough1', 'Zana Sadiku');
    expect(d.finish).toHaveBeenCalledWith('#/');
  });
});

describe('forgot password page', () => {
  const email = (root: HTMLElement, v: string) => { (root.querySelector('input[type="email"]') as HTMLInputElement).value = v; };

  it('renders a labelled, required email field and a back link', () => {
    const root = renderForgotPage(deps());
    expect(root.querySelector('h1')!.textContent).toBe('Forgot your password?');
    expect(root.querySelector('a.back')).not.toBeNull();
    const input = root.querySelector('input[type="email"]')!;
    expect(input.getAttribute('autocomplete')).toBe('email');
    expect(input.hasAttribute('required')).toBe(true);
    expect(root.querySelector('button[type="submit"]')!.textContent).toBe('Send reset link');
  });

  it('sends the email once, then replaces the form with a confirmation', async () => {
    const d = deps();
    const root = renderForgotPage(d);
    document.body.replaceChildren(root);
    email(root, ' a@b.co ');
    submit(root);
    expect((root.querySelector('button[type="submit"]') as HTMLButtonElement).disabled).toBe(true);
    await flush();
    expect(d.api.forgotPassword).toHaveBeenCalledWith('a@b.co');
    expect(root.querySelector('form')).toBeNull();
    expect(root.textContent).toContain("If an account exists for a@b.co, we've sent a link to reset your password. It works for 30 minutes.");
    expect(document.activeElement).toBe(root.querySelector('[role="status"]'));
    expect(root.querySelector('.authcard a[href="#/login"]')).not.toBeNull();
  });

  it('shows the server message and keeps the form', async () => {
    const d = deps({ forgotPassword: vi.fn(async () => { throw new ApiError(429, 'Too many tries. Wait a minute.'); }) });
    const root = renderForgotPage(d);
    email(root, 'a@b.co');
    submit(root);
    await flush();
    expect(root.querySelector('[role="alert"]')!.textContent).toBe('Too many tries. Wait a minute.');
    expect((root.querySelector('button[type="submit"]') as HTMLButtonElement).disabled).toBe(false);
  });

  it('does not call the server without an email', () => {
    const d = deps();
    const root = renderForgotPage(d);
    submit(root);
    expect(d.api.forgotPassword).not.toHaveBeenCalled();
    expect(root.querySelector('[role="alert"]')!.textContent).toBe('Enter your email.');
  });
});

describe('reset password page', () => {
  const token = 't'.repeat(43);
  const type = (root: HTMLElement, v: string) => { (root.querySelector('input[type="password"]') as HTMLInputElement).value = v; };

  it('saves the new password and finishes on the account page', async () => {
    const d = deps();
    const root = renderResetPage(token, d);
    expect(root.querySelector('h1')!.textContent).toBe('Set a new password');
    expect(root.querySelector('input[type="password"]')!.getAttribute('autocomplete')).toBe('new-password');
    type(root, 'longenough1');
    submit(root);
    await flush();
    expect(d.api.resetPassword).toHaveBeenCalledWith(token, 'longenough1');
    expect(d.finish).toHaveBeenCalledWith('#/account');
  });

  it('rejects a short password locally', () => {
    const d = deps();
    const root = renderResetPage(token, d);
    type(root, 'short');
    submit(root);
    expect(d.api.resetPassword).not.toHaveBeenCalled();
    expect(root.querySelector('[role="alert"]')!.textContent).toContain('8');
  });

  it.each([
    ['This reset link is invalid or has expired. Ask for a new one.', true],
    ['That password is too common.', false],
  ])('400 "%s": offers a new link only for a dead link', async (msg, offers) => {
    const d = deps({ resetPassword: vi.fn(async () => { throw new ApiError(400, msg); }) });
    const root = renderResetPage(token, d);
    type(root, 'longenough1');
    submit(root);
    await flush();
    const alert = root.querySelector('[role="alert"]')!;
    expect(alert.textContent).toContain(msg);
    expect(!!alert.querySelector('a[href="#/forgot"]')).toBe(offers);
    expect(d.finish).not.toHaveBeenCalled();
    expect((root.querySelector('button[type="submit"]') as HTMLButtonElement).disabled).toBe(false);
  });
});

describe('account page', () => {
  it('says an account adds only a history, and shows it with a Download link only for finished jobs', async () => {
    const d = deps({ fetchHistory: vi.fn(async () => [job(), job({ id: 'b'.repeat(32), name: 'b.csv', status: 'processing' }), job({ id: 'c'.repeat(32), name: 'c.csv', status: 'expired' })]) }, meIn);
    const root = renderAccountPage(d);
    await flush();
    expect(root.textContent).toContain('zana@example.com');
    expect(root.textContent).toContain('Everything else is the same as without an account.');
    expect(root.textContent).not.toContain('400 MB');
    expect(root.textContent).not.toContain('24 hours');
    const rows = root.querySelectorAll('li.hist-row');
    expect(rows.length).toBe(3);
    expect(rows[0]!.querySelector('a[href="/api/jobs/' + 'a'.repeat(32) + '/download"]')).not.toBeNull();
    expect(rows[1]!.querySelector('a')).toBeNull();
    expect(rows[2]!.querySelector('a')).toBeNull();
    expect([...rows].map(r => r.querySelector('.hist-status')!.textContent)).toEqual(['Ready', 'Converting', 'Expired']);
    expect(rows[1]!.querySelector('.hist-ext')!.textContent).toBe('CSV');
    expect(root.querySelector('.hist-count')!.textContent).toBe('3 files');
    expect(root.querySelector('h2')!.textContent).toBe('Your files'); // the history comes first
  });

  it('looks again while a file is still converting, and stops once it is ready', async () => {
    vi.useFakeTimers();
    try {
      const fetchHistory = vi.fn()
        .mockResolvedValueOnce([job({ status: 'processing' })])
        .mockResolvedValue([job({ status: 'done' })]);
      const root = renderAccountPage(deps({ fetchHistory }, meIn));
      document.body.replaceChildren(root);
      await vi.advanceTimersByTimeAsync(0);
      expect(root.querySelector('.hist-status')!.textContent).toBe('Converting');
      await vi.advanceTimersByTimeAsync(3000);
      expect(root.querySelector('.hist-status')!.textContent).toBe('Ready');
      await vi.advanceTimersByTimeAsync(10000);
      expect(fetchHistory).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it('formats dates as Today / Yesterday / a short date', () => {
    const now = new Date(2026, 11, 22, 15, 0);
    expect(when(new Date(2026, 11, 22, 9, 5).getTime() / 1000, now)).toBe('Today, 9:05 AM');
    expect(when(new Date(2026, 11, 21, 15, 42).getTime() / 1000, now)).toBe('Yesterday, 3:42 PM');
    expect(when(new Date(2026, 11, 3, 15, 42).getTime() / 1000, now)).toBe('Dec 3, 3:42 PM');
    expect(when(new Date(2025, 5, 1, 8, 0).getTime() / 1000, now)).toBe('Jun 1, 2025, 8:00 AM');
  });

  it('shows an empty state', async () => {
    const root = renderAccountPage(deps({ fetchHistory: vi.fn(async () => []) }, meIn));
    await flush();
    expect(root.textContent).toContain('No files yet');
    expect(root.querySelector('.hist-empty a')!.getAttribute('href')).toBe('#/convert');
  });

  it('deletes a job and removes its row', async () => {
    const d = deps({}, meIn);
    const root = renderAccountPage(d);
    await flush();
    (root.querySelector('li.hist-row button') as HTMLButtonElement).click();
    await flush();
    expect(d.api.deleteJob).toHaveBeenCalledWith('a'.repeat(32));
    expect(root.querySelectorAll('li.hist-row').length).toBe(0);
    expect((root.querySelector('.hist-empty') as HTMLElement).hidden).toBe(false);
  });

  it('logs out and finishes on the home page', async () => {
    const d = deps({}, meIn);
    const root = renderAccountPage(d);
    await flush();
    (Array.from(root.querySelectorAll('button')).find(b => b.textContent === 'Log out') as HTMLButtonElement).click();
    await flush();
    expect(d.api.logout).toHaveBeenCalled();
    expect(d.finish).toHaveBeenCalledWith('#/');
  });

  it('still finishes the logout when the server call fails, without an unhandled rejection', async () => {
    const d = deps({ logout: vi.fn(async () => { throw new Error('offline'); }) }, meIn);
    const root = renderAccountPage(d);
    await flush();
    (Array.from(root.querySelectorAll('button')).find(b => b.textContent === 'Log out') as HTMLButtonElement).click();
    await flush();
    expect(d.finish).toHaveBeenCalledWith('#/');
  });

  it('deleting the account needs the password and then finishes', async () => {
    const d = deps({}, meIn);
    const root = renderAccountPage(d);
    await flush();
    const pw = root.querySelector('details input[type="password"]') as HTMLInputElement;
    pw.value = 'secret123';
    (root.querySelector('details form') as HTMLFormElement).dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
    await flush();
    expect(d.api.deleteAccount).toHaveBeenCalledWith('secret123');
    expect(d.finish).toHaveBeenCalledWith('#/');
  });

  it('shows a wrong-password error for the delete and does not finish', async () => {
    const d = deps({ deleteAccount: vi.fn(async () => { throw new ApiError(401, 'Wrong email or password.'); }) }, meIn);
    const root = renderAccountPage(d);
    await flush();
    (root.querySelector('details input[type="password"]') as HTMLInputElement).value = 'x'.repeat(8);
    (root.querySelector('details form') as HTMLFormElement).dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
    await flush();
    expect(root.querySelector('details [role="alert"]')!.textContent).toBe('Wrong email or password.');
    expect(d.finish).not.toHaveBeenCalled();
  });
});

describe('account page name', () => {
  it('lets an account without a name add one, then reloads', async () => {
    const d = deps({}, meIn);
    const root = renderAccountPage(d);
    document.body.replaceChildren(root);
    expect(root.textContent).toContain('Add your name');
    const input = root.querySelector('.nameform input') as HTMLInputElement;
    input.value = '  Zana   Sadiku ';
    root.querySelector('.nameform')!.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
    await flush();
    expect(d.api.updateName).toHaveBeenCalledWith('Zana Sadiku');
    expect(d.finish).toHaveBeenCalledWith('#/account');
  });

  it('greets a named user and fills in the current name', () => {
    const root = renderAccountPage(deps({}, { ...meIn, user: { ...meIn.user, name: 'Zana Sadiku' } }));
    expect(root.querySelector('h1')!.textContent).toBe('Hi, Zana');
    expect((root.querySelector('.nameform input') as HTMLInputElement).value).toBe('Zana Sadiku');
  });
});
