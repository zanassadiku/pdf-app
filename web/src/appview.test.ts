import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createAppView } from './appview';
import { ANON_ME } from './auth';
import type { Route } from './router';

let appEl: HTMLElement, convertEl: HTMLElement, mainEl: HTMLElement, outside: HTMLButtonElement;
let scrollTop: ReturnType<typeof vi.fn>;

function setup() {
  document.body.replaceChildren();
  outside = document.createElement('button');
  mainEl = document.createElement('main'); appEl = document.createElement('div'); convertEl = document.createElement('div');
  const ch1 = document.createElement('h1'); convertEl.append(ch1);
  mainEl.append(appEl, convertEl); document.body.append(outside, mainEl);
  scrollTop = vi.fn();
  const auth = { me: ANON_ME, finish: vi.fn(), api: { login: vi.fn(), signup: vi.fn(), updateName: vi.fn(), logout: vi.fn(), deleteAccount: vi.fn(), fetchHistory: vi.fn(async () => []), deleteJob: vi.fn(), forgotPassword: vi.fn(), resetPassword: vi.fn() } };
  return createAppView({ doc: document, appView: appEl, convertView: convertEl, mainEl, scrollTop: scrollTop as () => void, auth });
}
const focused = () => document.activeElement;
const h1 = () => appEl.querySelector('h1');
const go = (v: ReturnType<typeof setup>, r: Route) => v.onRoute(r);

beforeEach(() => { document.title = ''; });

describe('appview focus and scroll', () => {
  it('does not steal focus or scroll on initial load', () => {
    const v = setup();
    go(v, { name: 'home' });
    expect(focused()).toBe(document.body);
    expect(scrollTop).not.toHaveBeenCalled();
  });

  it('moves focus to the heading and scrolls when navigating from a focused control on home', () => {
    const v = setup(); go(v, { name: 'home' });
    appEl.querySelector<HTMLButtonElement>('.hdrop button')!.focus();
    go(v, { name: 'how' });
    expect(focused()).toBe(h1());
    expect(h1()!.textContent).toBe('How Convertly works');
    expect(scrollTop).toHaveBeenCalledTimes(1);
  });

  it('home <-> notfound counts as a navigation', () => {
    const v = setup(); go(v, { name: 'home' });
    go(v, { name: 'notfound' });
    expect(focused()).toBe(h1());
    expect(h1()!.textContent).toBe('Page not found');
    go(v, { name: 'home' });
    expect(focused()).toBe(h1());
    expect(scrollTop).toHaveBeenCalledTimes(2);
  });

  it('a same-route visit does not steal focus from elsewhere', () => {
    const v = setup(); go(v, { name: 'home' });
    outside.focus();
    go(v, { name: 'home' });
    expect(focused()).toBe(outside);
  });

  it('convert route: no focus move on first load, heading focus on navigation', () => {
    const v = setup(); go(v, { name: 'convert' });
    expect(focused()).toBe(document.body);
    go(v, { name: 'home' }); go(v, { name: 'convert' });
    expect(focused()).toBe(convertEl.querySelector('h1'));
  });
});

describe('pages', () => {
  it('old PDF tool links (#/t/...) show Page not found', () => {
    const v = setup(); go(v, { name: 'notfound' });
    expect(h1()!.textContent).toBe('Page not found');
  });
  it('terms and privacy pages render with their titles', () => {
    const v = setup(); go(v, { name: 'terms' });
    expect(h1()!.textContent).toBe('Terms & Conditions');
    expect(document.title).toBe('Terms & Conditions · Convertly');
    go(v, { name: 'privacy' });
    expect(h1()!.textContent).toBe('Privacy Policy');
  });
});

describe('account routes', () => {
  it('renders the login page inside the app view', () => {
    const v = setup(); go(v, { name: 'login' });
    expect(appEl.hidden).toBe(false);
    expect(h1()!.textContent).toBe('Log in');
  });
  it('renders the signup page', () => {
    const v = setup(); go(v, { name: 'signup' });
    expect(h1()!.textContent).toBe('Create your account');
  });
  it('renders the forgot and reset pages, keeping the token out of the title', () => {
    const v = setup(); go(v, { name: 'forgot' });
    expect(h1()!.textContent).toBe('Forgot your password?');
    expect(document.title).toBe('Forgot password · Convertly');
    go(v, { name: 'reset', token: 'secretToken_0123456789' });
    expect(h1()!.textContent).toBe('Set a new password');
    expect(document.title).toBe('Set a new password · Convertly');
  });
  it('redirects the account page to login when logged out', () => {
    window.location.hash = '#/account';
    const v = setup(); go(v, { name: 'account' });
    expect(window.location.hash).toBe('#/login');
    expect(h1()).toBeNull();
    expect(sessionStorage.getItem('cv_return')).toBe('#/account');
  });
});
