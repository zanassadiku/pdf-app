// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ANON_ME } from './auth';
import { renderAccountControl } from './authHeader';

const me = { user: { id: 1, email: 'zana@example.com' }, limits: ANON_ME.limits };
let host: HTMLElement;
beforeEach(() => { document.body.replaceChildren(); host = document.createElement('div'); document.body.append(host); });

describe('renderAccountControl', () => {
  it('shows a Log in link when logged out', () => {
    renderAccountControl(host, ANON_ME, vi.fn());
    const a = host.querySelector('a')!;
    expect(a.getAttribute('href')).toBe('#/login');
    expect(a.textContent).toBe('Log in');
  });

  it('shows the first name with its initial, and the full name and email in the menu', () => {
    renderAccountControl(host, { ...me, user: { ...me.user, name: 'Zana Sadiku' } }, vi.fn());
    const btn = host.querySelector('button')!;
    expect(btn.querySelector('.acct-av')!.textContent).toBe('Z');
    expect(btn.querySelector('.acct-name')!.textContent).toBe('Zana');
    expect(btn.getAttribute('aria-label')).toBe('Account menu for Zana Sadiku');
    expect(host.querySelector('.acct-who')!.textContent).toBe('Zana Sadikuzana@example.com');
  });

  it('falls back to the start of the email for accounts without a name; opens on click and closes on Escape', () => {
    renderAccountControl(host, me, vi.fn());
    const btn = host.querySelector('button')!;
    expect(btn.querySelector('.acct-name')!.textContent).toBe('zana');
    expect(btn.getAttribute('aria-expanded')).toBe('false');
    btn.click();
    expect(btn.getAttribute('aria-expanded')).toBe('true');
    expect(host.querySelector('a[href="#/account"]')).not.toBeNull();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    expect(btn.getAttribute('aria-expanded')).toBe('false');
  });

  it('closes on an outside click and calls onLogout from the menu', () => {
    const out = vi.fn();
    renderAccountControl(host, me, out);
    const btn = host.querySelector('button')!;
    btn.click();
    document.body.click();
    expect(btn.getAttribute('aria-expanded')).toBe('false');
    btn.click();
    (Array.from(host.querySelectorAll('button')).find(b => b.textContent === 'Log out') as HTMLButtonElement).click();
    expect(out).toHaveBeenCalledOnce();
  });

  it('cleanup removes the document listeners and the markup', () => {
    const stop = renderAccountControl(host, me, vi.fn());
    stop();
    expect(host.childElementCount).toBe(0);
  });
});
