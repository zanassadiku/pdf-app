import { backLink } from './backLink';
import { h } from './dom';
import { hashFor, type Route } from './router';
import type { ToolsCatalog } from './tools-types';

const FORMATS = ['PDF', 'DOCX', 'JPG', 'PNG', 'MP3', 'MP4', 'XLSX', 'CSV', 'EPUB', 'TXT', 'HTML', 'WEBP'];
/**
 * Moving strip of format chips; each chip opens the converter. The list is doubled so the loop is seamless:
 * only the first copy on the first rail is reachable by keyboard and screen readers, the rest are visual repeats.
 */
const chip = (f: string, repeat: boolean) =>
  h('a', { class: 'fchip', href: hashFor({ name: 'convert' }), 'aria-label': repeat ? undefined : `Convert ${f} files`,
    'aria-hidden': repeat ? 'true' : undefined, tabindex: repeat ? '-1' : undefined }, f);
const rail = (dir: 'l' | 'r') =>
  h('div', { class: `flow-rail ${dir}` },
    h('div', { class: 'flow-track' }, ...[...FORMATS, ...FORMATS].map((f, i) => chip(f, dir === 'r' || i >= FORMATS.length))));
const flow = () =>
  h('div', { class: 'flow' }, rail('l'), rail('r'));

const card = (route: Route, title: string, blurb: string, i: number) => {
  const a = h('a', { class: 'tcard', href: hashFor(route) }, h('span', { class: 'tt' }, title), h('span', { class: 'tb' }, blurb));
  a.style.setProperty('--i', String(i));
  return a;
};
const section = (title: string, cards: HTMLElement[]) =>
  h('section', { class: 'tgroup' }, h('h2', { class: 'lede' }, title), h('div', { class: 'tgrid' }, ...cards));

const STEPS: [string, string][] = [
  ['Pick a tool', 'Convert, merge, compress, sign and more.'],
  ['Drop your file', 'Drag it in or tap to choose. Nothing to install.'],
  ['Download the result', 'Ready in seconds, then deleted from the server.'],
];
const WHY: [string, string][] = [
  ['Free', 'No watermarks, no sign-up needed.'],
  ['Private', 'Files are deleted automatically: within 1 hour, or 24 hours if you log in.'],
  ['Every format', 'PDF, Office files, images, audio, video and ebooks.'],
  ['Works everywhere', 'On your computer, on Android with the app, and on iPhone in Safari (Share, then Add to Home Screen).'],
];

const block = (id: string, title: string, ...body: HTMLElement[]) =>
  h('section', { class: 'about-block', 'aria-labelledby': id }, h('h2', { class: 'lede', id }, title), ...body);

/** The "How it works" page: a heading, a short intro, the explainer, and a way back to the tools. */
export function renderHowPage(loggedIn: boolean): HTMLElement {
  return h('div', { class: 'home how' }, backLink(),
    h('section', { class: 'hero' },
      h('h1', { class: 'headline' }, 'How ', h('em', {}, 'Convertly'), ' works'),
      h('p', { class: 'sub' }, 'A free, private toolbox for PDFs and every other file. Here is what it does and how to use it.')),
    about(loggedIn),
    h('p', { class: 'how-back' }, h('a', { class: 'btn ghost', href: hashFor({ name: 'home' }) }, 'See all tools')));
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
    h('span', { class: 'tb' }, 'Log in to get a history of your conversions, bigger files (up to 400 MB), and your files kept for 24 hours. Everything else stays free without an account.'),
    cta);
  return h('section', { class: 'about' },
    block('about-how', 'How it works', steps),
    block('about-why', 'Why Convertly', why),
    block('about-acct', 'Free account (optional)', account));
}

export function renderHome(
  catalog: ToolsCatalog | null,
  state: 'loading' | 'ready' | 'failed',
  go: (r: Route) => void,
): HTMLElement {
  const root = h('div', { class: 'home' });
  root.append(
    h('section', { class: 'hero' },
      h('h1', { class: 'headline' }, 'Every PDF tool, ', h('em', {}, 'beautifully'), ' simple.'),
      h('p', { class: 'sub' }, 'Merge, split, compress, convert and more. Free, no account needed, and gone from the server within the hour (24 hours if you log in).'),
      flow()),
    section('Convert', [card({ name: 'convert' }, 'Convert', 'Turn any file into another format.', 0)]),
  );
  if (state === 'loading') {
    const sk = Array.from({ length: 6 }, () => h('div', { class: 'tcard skel', 'aria-busy': 'true' }, h('span', { class: 'tt' }), h('span', { class: 'tb' })));
    root.append(h('section', { class: 'tgroup' }, h('div', { class: 'tgrid' }, ...sk)));
  } else if (state === 'failed' || !catalog) {
    root.append(h('div', { class: 'tfail' },
      h('p', { role: 'status' }, "Couldn't load the PDF tools."),
      h('button', { class: 'btn ghost', type: 'button', onclick: () => go({ name: 'home' }) }, 'Try again')));
  } else {
    let i = 1;
    for (const g of catalog.groups) {
      const tools = catalog.tools.filter(t => t.group === g.id);
      if (tools.length) root.append(section(g.title, tools.map(t => card({ name: 'tool', id: t.id }, t.title, t.blurb, i++))));
    }
  }
  return root;
}
