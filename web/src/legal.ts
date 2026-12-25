import { backLink } from './backLink';
import { h } from './dom';

export type LegalPage = 'terms' | 'privacy';

type Section = [title: string, paragraphs: string[]];

// Keep these in step with the backend: job_ttl_seconds (1 h), max_upload_mb (200), rate_limit_per_minute (30),
// output_formats, session_days (30), HISTORY_PRUNE_AFTER (30 days) and the per-minute rate-limit key (about a minute).
const TERMS: Section[] = [
  ['Using Convertly', [
    'Convertly is a free online service that converts files from one format to another. By using it you agree to these terms.',
  ]],
  ['What it does', [
    'You upload a file, pick one of the formats offered for it (for example PDF to Word, image to JPG or video to MP3) and download the result.',
    'Convertly only converts files. It does not edit or share them, and it deletes them within 1 hour.',
  ]],
  ['Your files', [
    'You keep every right to the files you upload and to the results. We do not claim any ownership.',
    'Only upload files you own or are allowed to use. Do not upload anything illegal, harmful, or that contains malware.',
  ]],
  ['Limits', [
    'Conversions are free and there is no daily limit. Files can be up to 200 MB (some formats, such as documents, allow less), and up to 30 conversions can start per minute.',
    'These limits are the same for everyone, with or without an account. We may change them to keep the service running smoothly.',
  ]],
  ['Accounts', [
    'An account is optional and free. It only adds a history of the files you convert.',
    'Keep your password safe; you are responsible for what happens with your account. You can delete your account at any time on the My account page.',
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
    'We may update these terms. Using Convertly after a change means you accept the new terms.',
  ]],
];

const PRIVACY: Section[] = [
  ['In short', [
    'Your files are only used to make the file you asked for, and they are deleted automatically within 1 hour. No ads, no tracking, nothing sold.',
  ]],
  ['Files you upload', [
    'Files are used only to create your result. Nobody looks at them.',
    'The file you upload and the result are deleted automatically within 1 hour, for everyone, with or without an account.',
  ]],
  ['Account (optional)', [
    'If you create an account we store your name, your email address and your password. The password is stored only as a secure hash, never as plain text.',
    'When you log in we set one cookie that keeps you logged in for up to 30 days.',
    'If you ask to reset your password, we send one email to your address, through our email provider, with a link that works for 30 minutes and can be used once.',
  ]],
  ['File history', [
    'When you are logged in, My account shows the names of the files you converted, the formats and when. Only you can see this list. Entries are removed after 30 days. The files themselves are still deleted within 1 hour.',
  ]],
  ['IP address', [
    'We use your IP address only to protect the service from abuse, by limiting how many conversions can start per minute. It is kept only in temporary memory and removed automatically within a few minutes.',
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
    'We may update this policy. Any change is shown on this page.',
  ]],
];

/** Terms & Conditions or Privacy Policy: a heading, a one-line summary, then short titled sections. */
export function renderLegalPage(page: LegalPage): HTMLElement {
  const title = page === 'terms' ? 'Terms & Conditions' : 'Privacy Policy';
  const sections = page === 'terms' ? TERMS : PRIVACY;
  return h('div', { class: 'legal' }, backLink(),
    h('section', { class: 'hero' },
      h('h1', { class: 'headline' }, title),
      h('p', { class: 'sub' }, page === 'terms' ? 'The simple rules for using Convertly.' : 'What happens to your files and your data.')),
    ...sections.map(([t, ps], i) => h('section', { class: 'legal-s', 'aria-labelledby': `legal-${i}` },
      h('h2', { class: 'lede', id: `legal-${i}` }, t),
      ...ps.map(p => h('p', {}, p)))));
}
