import { backLink } from './backLink';
import { h } from './dom';
import { hashFor } from './router';
import { quotaNote, type Quota } from './quota';

const STEPS: [string, string][] = [
  ['Drop your file', 'Drag it in or tap to choose. Nothing to install.'],
  ['Pick a format', 'PDF, Word, JPG, MP3, MP4 and many more.'],
  ['Download the result', 'Ready in seconds, then deleted from the server.'],
];
const WHY: [string, string][] = [
  ['Free', 'No watermarks. 5 conversions a day without an account, unlimited with a free one.'],
  ['Private', 'Files are deleted automatically: within 1 hour, or 24 hours if you log in.'],
  ['Every format', 'Documents, images, audio, video, spreadsheets and ebooks.'],
  ['Works everywhere', 'On your computer, on Android with the app, and on iPhone in Safari (Share, then Add to Home Screen).'],
];

const block = (id: string, title: string, ...body: HTMLElement[]) =>
  h('section', { class: 'about-block', 'aria-labelledby': id }, h('h2', { class: 'lede', id }, title), ...body);

/** The "How it works" page: a heading, a short intro, the explainer, and a way to start converting. */
export function renderHowPage(loggedIn: boolean): HTMLElement {
  return h('div', { class: 'home how' }, backLink(),
    h('section', { class: 'hero' },
      h('h1', { class: 'headline' }, 'How ', h('em', {}, 'Convertly'), ' works'),
      h('p', { class: 'sub' }, 'A free, private converter for every kind of file. Here is what it does and how to use it.')),
    about(loggedIn),
    h('p', { class: 'how-back' }, h('a', { class: 'btn ghost', href: hashFor({ name: 'convert' }) }, 'Start converting')));
}

/** "How it works / Why Convertly / Free account" explainer for the How it works page. */
function about(loggedIn: boolean): HTMLElement {
  const steps = h('ol', { class: 'steps' }, ...STEPS.map(([t, b], i) => {
    const li = h('li', { class: 'step' }, h('span', { class: 'st-n', 'aria-hidden': 'true' }, String(i + 1)), h('span', { class: 'st-t' }, t), h('span', { class: 'st-b' }, b));
    li.style.setProperty('--i', String(i));
    return li;
  }));
  const why = h('div', { class: 'tgrid why' }, ...WHY.map(([t, b], i) => {
    const c = h('div', { class: 'tcard acard' }, h('span', { class: 'tt' }, t), h('span', { class: 'tb' }, b));
    c.style.setProperty('--i', String(i));
    return c;
  }));
  const cta = loggedIn
    ? h('a', { class: 'btn ghost', href: hashFor({ name: 'account' }) }, 'Open my account')
    : h('a', { class: 'btn', href: hashFor({ name: 'signup' }) }, 'Create account');
  const account = h('div', { class: 'tcard acard perks' },
    h('span', { class: 'tb' }, 'Log in to get unlimited conversions, a history of your conversions, bigger files (up to 400 MB), and your files kept for 24 hours. Without an account you get 5 free conversions a day.'),
    cta);
  return h('section', { class: 'about' },
    block('about-how', 'How it works', steps),
    block('about-why', 'Why Convertly', why),
    block('about-acct', 'Free account (optional)', account));
}

// ---------------------------------------------------------------------------------------------
// Home: the headline and one big upload card. Nothing else.
// ---------------------------------------------------------------------------------------------

export interface HomeDeps {
  /** Files dropped or chosen on the home upload card: hand them to the converter and open it. */
  onFiles?: (files: FileList) => void;
  /** Today's free conversions, shown under the upload card to visitors who are not logged in. */
  quota?: () => Promise<Quota>;
}

const SVG = 'http://www.w3.org/2000/svg';
const UPLOAD = ['M12 15V4m0 0L7.5 8.5M12 4l4.5 4.5', 'M5 14v3.5A2.5 2.5 0 0 0 7.5 20h9a2.5 2.5 0 0 0 2.5-2.5V14'];
/** The upload line icon (24x24, stroked in the current colour); decorative only. */
function icon(paths: string[]): SVGSVGElement {
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  svg.setAttribute('class', 'ico');
  for (const d of paths) {
    const p = document.createElementNS(SVG, 'path');
    p.setAttribute('d', d);
    svg.append(p);
  }
  return svg;
}

/** The big upload card at the top of home: choose or drop a file and it opens in the converter. */
function uploadCard(onFiles?: (files: FileList) => void, quota?: () => Promise<Quota>): HTMLElement {
  const input = h('input', { type: 'file', class: 'sr', tabindex: '-1', 'aria-hidden': 'true' });
  const pick = h('button', { class: 'btn hpick', type: 'button' }, icon(UPLOAD), 'Select file');
  const card = h('section', { class: 'hdrop', 'aria-labelledby': 'hdrop-t' },
    h('span', { class: 'hdrop-ico' }, icon(UPLOAD)),
    h('h2', { class: 'hdrop-t', id: 'hdrop-t' }, 'Select your file to convert'),
    h('p', { class: 'hdrop-s' }, 'or drop your file here'),
    pick, input, quota ? quotaNote(quota) : null);
  const take = (files: FileList | null | undefined) => { if (files?.length && onFiles) onFiles(files); };
  pick.addEventListener('click', () => input.click());
  input.addEventListener('change', () => { take(input.files); input.value = ''; });
  card.addEventListener('click', e => { const t = e.target as Element; if (t === card || t.closest('.hdrop-ico, .hdrop-t, .hdrop-s')) input.click(); });
  card.addEventListener('dragover', e => { e.preventDefault(); card.classList.add('over'); });
  card.addEventListener('dragleave', () => card.classList.remove('over'));
  card.addEventListener('drop', e => { e.preventDefault(); card.classList.remove('over'); take(e.dataTransfer?.files); });
  return card;
}

export function renderHome(deps: HomeDeps = {}): HTMLElement {
  return h('div', { class: 'home' },
    h('section', { class: 'hero' },
      h('h1', { class: 'headline' }, 'Every file, ', h('em', {}, 'converted'), '.'),
      h('p', { class: 'sub' }, 'Documents, images, audio, video and spreadsheets. Free, private, right in your browser.')),
    uploadCard(deps.onFiles, deps.quota));
}
