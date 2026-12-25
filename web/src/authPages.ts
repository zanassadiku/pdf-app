import { backLink } from './backLink';
import { ApiError } from './api';
import type { HistoryJob, Me } from './auth';
import { h } from './dom';
import { takeReturn } from './returnTo';

export interface AuthPageDeps {
  api: {
    login(email: string, password: string): Promise<unknown>;
    signup(email: string, password: string, name: string): Promise<unknown>;
    updateName(name: string): Promise<unknown>;
    logout(): Promise<void>;
    deleteAccount(password: string): Promise<void>;
    fetchHistory(): Promise<HistoryJob[]>;
    deleteJob(id: string): Promise<void>;
    forgotPassword(email: string): Promise<void>;
    resetPassword(token: string, password: string): Promise<unknown>;
  };
  me: Me;
  finish(hash: string): void; // go to this hash and reload the page, so every cached limit refreshes
}

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Please try again.');
let uid = 0;

function field(label: string, type: string, autocomplete: string, extra: Record<string, unknown> = {}) {
  const id = `f${++uid}`;
  const input = h('input', { id, type, autocomplete, required: true, ...extra });
  return { input, row: h('div', { class: 'opt' }, h('label', { for: id }, label), input) };
}

/** Show an error and move focus to it, so keyboard and screen-reader users land on the message. */
function showError(el: HTMLElement, msg: string) {
  el.textContent = msg;
  el.focus();
}

/** An email typed on the login page that has no account: sign-up starts with it filled in. */
let carriedEmail = '';

/** Login with an email that has no account: say so, and offer sign-up with the email carried over. */
function showNoAccount(el: HTMLElement, email: string) {
  el.replaceChildren(
    h('strong', {}, 'No account found'),
    h('span', {}, `There's no account for ${email}. Creating one is free and takes a few seconds.`),
    h('a', { class: 'btn sm', href: '#/signup', onclick: () => { carriedEmail = email; } }, 'Create an account'));
  el.focus();
}

const badLength = (pass: string) => pass.length < 8 || pass.length > 128;
const BAD_LENGTH = 'Use a password of 8 to 128 characters.';

function busy(btn: HTMLButtonElement, on: boolean, idle: string, working: string) {
  btn.disabled = on;
  btn.textContent = on ? working : idle;
}

export function renderAuthPage(mode: 'login' | 'signup', d: AuthPageDeps): HTMLElement {
  const signup = mode === 'signup';
  const name = signup ? field('Full name', 'text', 'name', { maxlength: 60, autocapitalize: 'words' }) : null;
  const email = field('Email', 'email', 'email', { inputmode: 'email', autocapitalize: 'none', spellcheck: 'false' });
  const pw = field('Password', 'password', signup ? 'new-password' : 'current-password', signup ? { minlength: 8, maxlength: 128 } : {});
  const alert = h('div', { class: 'form-err', role: 'alert', tabindex: '-1' });
  if (signup && carriedEmail) { email.input.value = carriedEmail; carriedEmail = ''; }
  const idle = signup ? 'Create account' : 'Log in';
  const btn = h('button', { class: 'btn', type: 'submit' }, idle);
  const form = h('form', { class: 'authform', novalidate: true }, name?.row, email.row, pw.row,
    signup ? null : h('a', { class: 'forgot', href: '#/forgot' }, 'Forgot password?'),
    alert, btn);
  form.addEventListener('submit', e => {
    e.preventDefault();
    const em = email.input.value.trim();
    const pass = pw.input.value;
    const nm = name ? name.input.value.trim().replace(/\s+/g, ' ') : '';
    alert.textContent = '';
    if (name && (!nm || nm.length > 60)) { showError(alert, 'Enter your name (up to 60 characters).'); return; }
    if (!em || !pass) { showError(alert, 'Enter your email and password.'); return; }
    if (signup && badLength(pass)) { showError(alert, BAD_LENGTH); return; }
    busy(btn, true, idle, signup ? 'Creating…' : 'Logging in…');
    (signup ? d.api.signup(em, pass, nm) : d.api.login(em, pass)).then(
      () => d.finish(takeReturn()),
      err => {
        busy(btn, false, idle, '');
        if (!signup && err instanceof ApiError && err.status === 404) showNoAccount(alert, em);
        else showError(alert, errText(err));
      },
    );
  });
  return h('section', { class: 'tpage authpage' },
    backLink(),
    h('h1', { class: 'headline' }, signup ? 'Create your account' : 'Log in'),
    h('p', { class: 'sub' }, signup ? 'Free. Keeps a history of the files you convert.' : 'Welcome back.'),
    h('div', { class: 'panel authcard' }, form,
      h('p', { class: 'switch' }, signup ? 'Already have an account? ' : 'New here? ',
        h('a', { href: signup ? '#/login' : '#/signup' }, signup ? 'Log in' : 'Create an account'))));
}

/** Ask for a reset link. The answer is the same whether or not the email has an account. */
export function renderForgotPage(d: AuthPageDeps): HTMLElement {
  const email = field('Email', 'email', 'email', { inputmode: 'email', autocapitalize: 'none', spellcheck: 'false' });
  const alert = h('div', { class: 'form-err', role: 'alert', tabindex: '-1' });
  const idle = 'Send reset link';
  const btn = h('button', { class: 'btn', type: 'submit' }, idle);
  const form = h('form', { class: 'authform', novalidate: true }, email.row, alert, btn);
  const card = h('div', { class: 'panel authcard' }, form);
  form.addEventListener('submit', e => {
    e.preventDefault();
    const em = email.input.value.trim();
    alert.textContent = '';
    if (!em) { showError(alert, 'Enter your email.'); return; }
    busy(btn, true, idle, 'Sending…');
    d.api.forgotPassword(em).then(() => {
      const done = h('p', { role: 'status', tabindex: '-1' },
        `If an account exists for ${em}, we've sent a link to reset your password. It works for 30 minutes. Check your spam folder too.`);
      card.replaceChildren(done, h('p', { class: 'switch' }, h('a', { href: '#/login' }, 'Log in')));
      done.focus();
    }, err => { busy(btn, false, idle, ''); showError(alert, errText(err)); });
  });
  return h('section', { class: 'tpage authpage' },
    backLink(),
    h('h1', { class: 'headline' }, 'Forgot your password?'),
    h('p', { class: 'sub' }, "Enter your email and we'll send you a link to set a new one."),
    card);
}

/** Opened from the emailed link: set a new password, which also logs the user in. */
export function renderResetPage(token: string, d: AuthPageDeps): HTMLElement {
  const pw = field('New password', 'password', 'new-password', { minlength: 8, maxlength: 128 });
  const alert = h('div', { class: 'form-err', role: 'alert', tabindex: '-1' });
  const idle = 'Save new password';
  const btn = h('button', { class: 'btn', type: 'submit' }, idle);
  const form = h('form', { class: 'authform', novalidate: true }, pw.row, alert, btn);
  form.addEventListener('submit', e => {
    e.preventDefault();
    const pass = pw.input.value;
    alert.textContent = '';
    if (badLength(pass)) { showError(alert, BAD_LENGTH); return; }
    busy(btn, true, idle, 'Saving…');
    d.api.resetPassword(token, pass).then(
      () => d.finish('#/account'),
      err => {
        busy(btn, false, idle, '');
        const msg = errText(err);
        showError(alert, msg);
        // A dead link cannot be retried (a weak password can): offer a new one.
        if (err instanceof ApiError && err.status === 400 && /reset link/i.test(msg)) {
          alert.append(h('a', { href: '#/forgot' }, 'Ask for a new link'));
        }
      },
    );
  });
  return h('section', { class: 'tpage authpage' },
    backLink(),
    h('h1', { class: 'headline' }, 'Set a new password'),
    h('div', { class: 'panel authcard' }, form));
}

/** "Today, 3:42 PM", "Yesterday, 9:05 AM" or "Dec 3, 3:42 PM". */
export function when(t: number, now = new Date()): string {
  const d = new Date(t * 1000);
  const time = d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 86400000);
  if (diff === 0) return `Today, ${time}`;
  if (diff === 1) return `Yesterday, ${time}`;
  return `${d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(d.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }) })}, ${time}`;
}

const STATUS: Record<string, string> = { done: 'Ready', queued: 'Waiting', processing: 'Converting', failed: 'Failed', expired: 'Expired' };
const busyJob = (j: HistoryJob) => j.status === 'queued' || j.status === 'processing';
/** "sales report.csv" -> "CSV"; names without an extension get "FILE". */
const extOf = (name: string) => (/\.([a-z0-9]{1,5})(?:\s|$)/i.exec(name)?.[1] ?? 'file').toUpperCase();

export function renderAccountPage(d: AuthPageDeps): HTMLElement {
  const { me } = d;
  const list = h('ul', { class: 'hist' });
  const status = h('p', { class: 'note', role: 'status' }, 'Loading your files…');
  const count = h('span', { class: 'hist-count' });
  const empty = h('div', { class: 'hist-empty', hidden: true },
    h('p', {}, 'No files yet. Files you convert while logged in show up here.'),
    h('a', { class: 'btn sm', href: '#/convert' }, 'Convert a file'));
  const showCount = () => {
    const n = list.childElementCount;
    count.textContent = n ? `${n} ${n === 1 ? 'file' : 'files'}` : '';
    empty.hidden = n > 0;
  };

  const row = (j: HistoryJob) => {
    const li = h('li', { class: `hist-row s-${j.status}` });
    const del = h('button', { class: 'btn ghost sm', type: 'button', 'aria-label': `Delete ${j.name}` }, 'Delete');
    del.addEventListener('click', () => {
      del.disabled = true;
      d.api.deleteJob(j.id).then(() => { li.remove(); showCount(); }, err => { del.disabled = false; status.textContent = errText(err); });
    });
    li.append(
      h('span', { class: 'hist-ext', 'aria-hidden': 'true' }, extOf(j.name)),
      h('div', { class: 'hist-main' },
        h('span', { class: 'hist-name' }, j.name),
        h('span', { class: 'hist-meta' }, h('span', { class: 'hist-kind' }, j.kind), ' · ', h('span', { class: 'hist-when' }, when(j.created_at)))),
      h('span', { class: `hist-status s-${j.status}` }, STATUS[j.status] ?? j.status),
      h('div', { class: 'hist-acts' },
        ...(j.status === 'done' ? [h('a', { class: 'btn sm', href: `/api/jobs/${j.id}/download` }, 'Download')] : []), del));
    return li;
  };

  let timer: ReturnType<typeof setTimeout> | undefined;
  const load = () => d.api.fetchHistory().then(jobs => {
    list.replaceChildren(...jobs.map(row));
    status.textContent = '';
    showCount();
    // Something still converting: look again shortly, as long as the page is open.
    clearTimeout(timer);
    if (jobs.some(busyJob)) timer = setTimeout(() => { if (page.isConnected) void load(); }, 3000);
  }, err => { status.textContent = errText(err); });
  void load();

  const nameField = field('Your name', 'text', 'name', { maxlength: 60, autocapitalize: 'words', value: me.user?.name ?? '' });
  const nameMsg = h('div', { class: 'form-err', role: 'alert', tabindex: '-1' });
  const nameOk = h('p', { class: 'form-ok', role: 'status' });
  const nameBtn = h('button', { class: 'btn sm', type: 'submit' }, 'Save name');
  const nameForm = h('form', { class: 'authform nameform', novalidate: true },
    me.user?.name ? null : h('p', { class: 'note' }, 'Add your name. It is shown in the top right instead of your email.'),
    nameField.row, nameMsg, nameOk, nameBtn);
  nameForm.addEventListener('submit', e => {
    e.preventDefault();
    const nm = nameField.input.value.trim().replace(/\s+/g, ' ');
    nameMsg.textContent = ''; nameOk.textContent = '';
    if (!nm || nm.length > 60) { showError(nameMsg, 'Enter your name (up to 60 characters).'); return; }
    nameBtn.disabled = true;
    d.api.updateName(nm).then(() => d.finish('#/account'), err => { nameBtn.disabled = false; showError(nameMsg, errText(err)); });
  });

  const logoutBtn = h('button', { class: 'btn ghost', type: 'button' }, 'Log out');
  logoutBtn.addEventListener('click', () => { d.api.logout().catch(() => undefined).finally(() => d.finish('#/')); });

  const delPw = field('Your password', 'password', 'current-password');
  const delErr = h('p', { class: 'form-err', role: 'alert', tabindex: '-1' });
  const delBtn = h('button', { class: 'btn ghost', type: 'submit' }, 'Delete my account');
  const delForm = h('form', { class: 'authform' }, h('p', { class: 'note' }, 'This removes your login and history. It cannot be undone.'), delPw.row, delErr, delBtn);
  delForm.addEventListener('submit', e => {
    e.preventDefault();
    delErr.textContent = '';
    if (!delPw.input.value) { showError(delErr, 'Enter your password to confirm.'); return; }
    delBtn.disabled = true;
    d.api.deleteAccount(delPw.input.value).then(() => d.finish('#/'), err => { delBtn.disabled = false; showError(delErr, errText(err)); });
  });

  const page = h('section', { class: 'tpage authpage acctpage' },
    backLink(),
    h('h1', { class: 'headline' }, me.user?.name ? `Hi, ${me.user.name.split(' ')[0]}` : 'My account'),
    h('p', { class: 'sub' }, me.user?.email ?? ''),
    h('section', { class: 'hist-box', 'aria-labelledby': 'hist-t' },
      h('div', { class: 'hist-head' }, h('h2', { class: 'subhead', id: 'hist-t' }, 'Your files'), count),
      h('p', { class: 'note' }, 'Everything you convert while logged in. Downloads are deleted after 1 hour; this list keeps the last 30 days.'),
      status, list, empty),
    h('div', { class: 'acct-grid' },
      h('div', { class: 'panel authcard' }, h('h2', { class: 'subhead' }, 'Profile'), nameForm),
      h('div', { class: 'panel authcard' },
        h('h2', { class: 'subhead' }, 'Your account'),
        h('p', {}, 'Your account keeps a history of the files you convert. Everything else is the same as without an account.'),
        logoutBtn)),
    h('details', { class: 'danger' }, h('summary', {}, 'Delete account'), delForm));
  return page;
}
