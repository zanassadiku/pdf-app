import { backLink } from './backLink';
import { h } from './dom';

export type LegalPage = 'terms' | 'privacy';

export const LAST_UPDATED = '25 December 2026';

type Section = [title: string, paragraphs: string[]];

// Keep these in step with the backend: job_ttl_seconds (1 h), user_job_ttl_seconds (24 h), session_days (30),
// HISTORY_PRUNE_AFTER (30 days), the guest quota key (2 days) and the 5-a-day guest limit.
const TERMS: Section[] = [
  ['Using Convertly', [
    'Convertly is a free online service for converting files and working with PDFs. By using it you agree to these terms.',
  ]],
  ['Your files', [
    'You keep every right to the files you upload and to the results. We do not claim any ownership.',
    'Only upload files you own or are allowed to use. Do not upload anything illegal, harmful, or that contains malware.',
  ]],
  ['Limits', [
    'Without an account you get 5 free conversions a day. With a free account conversions are unlimited and larger files are allowed.',
    'We may change these limits, for example to keep the service running smoothly for everyone.',
  ]],
  ['Accounts', [
    'An account is optional. Keep your password safe; you are responsible for what happens with your account.',
    'You can delete your account at any time on the My account page.',
  ]],
  ['Fair use', [
    'Do not misuse the service: no attacks, no attempts to break or overload it, and no automated mass use.',
    'We may block access for anyone who breaks these terms.',
  ]],
  ['No guarantee', [
    'Convertly is provided as is, without any warranty. Conversions can sometimes lose formatting or detail, so check your result and keep your original file.',
    'We are not liable for any loss or damage that comes from using the service, as far as the law allows.',
  ]],
  ['Changes', [
    'We may update these terms. The date at the top shows the latest version. Using Convertly after a change means you accept the new terms.',
  ]],
];

const PRIVACY: Section[] = [
  ['In short', [
    'Your files are only used to make the file you asked for, and they are deleted automatically. No ads, no tracking, nothing sold.',
  ]],
  ['Files you upload', [
    'Files are used only to create your result. Nobody looks at them.',
    'They are deleted automatically within 1 hour, or within 24 hours if you are logged in.',
  ]],
  ['Account (optional)', [
    'If you create an account we store your name, your email address and your password. The password is stored only as a secure hash, never as plain text.',
    'When you log in we set one cookie that keeps you logged in for up to 30 days.',
  ]],
  ['File history', [
    'When you are logged in, My account shows the names of the files you converted and when. Only you can see this list. Entries are removed after 30 days.',
  ]],
  ['IP address', [
    'We use your IP address to count the 5 free conversions a day and to protect the service from abuse. It is kept only in temporary memory and removed automatically within 2 days.',
  ]],
  ['Counter', [
    'The site shows how many files have been converted in total. This is just a number: it does not record who uploaded what.',
  ]],
  ['What we do not do', [
    'No advertising, no analytics or tracking tools, and no selling or sharing of your data with anyone.',
  ]],
  ['Storage in your browser', [
    'Your light or dark theme choice is saved in your browser. If you are sent to log in, the page you came from is remembered for that visit only.',
  ]],
  ['Your choices', [
    'You can use Convertly without an account.',
    'You can delete your account at any time on the My account page. This removes your account, your file history and your logins.',
  ]],
  ['Children', [
    'Convertly is not meant for children under 13.',
  ]],
  ['Changes', [
    'We may update this policy. The date at the top shows the latest version.',
  ]],
];

/** Terms & Conditions or Privacy Policy: a heading, the date, then short titled sections. */
export function renderLegalPage(page: LegalPage): HTMLElement {
  const title = page === 'terms' ? 'Terms & Conditions' : 'Privacy Policy';
  const sections = page === 'terms' ? TERMS : PRIVACY;
  return h('div', { class: 'legal' }, backLink(),
    h('section', { class: 'hero' },
      h('h1', { class: 'headline' }, title),
      h('p', { class: 'sub' }, `Last updated: ${LAST_UPDATED}`)),
    ...sections.map(([t, ps], i) => h('section', { class: 'legal-s', 'aria-labelledby': `legal-${i}` },
      h('h2', { class: 'lede', id: `legal-${i}` }, t),
      ...ps.map(p => h('p', {}, p)))));
}
