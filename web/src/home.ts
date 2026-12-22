import { backLink } from './backLink';
import { h } from './dom';
import { hashFor, type Route } from './router';
import type { ToolsCatalog } from './tools-types';
import type { FormatsResponse } from './types';
import { quotaNote, type Quota } from './quota';

const STEPS: [string, string][] = [
  ['Pick a tool', 'Convert, merge, compress, protect and more.'],
  ['Drop your file', 'Drag it in or tap to choose. Nothing to install.'],
  ['Download the result', 'Ready in seconds, then deleted from the server.'],
];
const WHY: [string, string][] = [
  ['Free', 'No watermarks. 5 conversions a day without an account, unlimited with a free one.'],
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
    h('span', { class: 'tb' }, 'Log in to get unlimited conversions, a history of your conversions, bigger files (up to 400 MB), and your files kept for 24 hours. Without an account you get 5 free conversions a day.'),
    cta);
  return h('section', { class: 'about' },
    block('about-how', 'How it works', steps),
    block('about-why', 'Why Convertly', why),
    block('about-acct', 'Free account (optional)', account));
}

// ---------------------------------------------------------------------------------------------
// Home: a big upload card, then four calm info blocks (formats, privacy, PDF tools, quality).
// ---------------------------------------------------------------------------------------------

export interface HomeDeps {
  /** Files dropped or chosen on the home upload card: hand them to the converter and open it. */
  onFiles?: (files: FileList) => void;
  /** The converter's formats, for the catalog. Leave out to show the catalog without formats. */
  formats?: () => Promise<FormatsResponse>;
  /** Today's free conversions, shown under the upload card to visitors who are not logged in. */
  quota?: () => Promise<Quota>;
}

const SVG = 'http://www.w3.org/2000/svg';
/** A small line icon (24x24, stroked in the current colour); decorative only. */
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
const I = {
  upload: ['M12 15V4m0 0L7.5 8.5M12 4l4.5 4.5', 'M5 14v3.5A2.5 2.5 0 0 0 7.5 20h9a2.5 2.5 0 0 0 2.5-2.5V14'],
  catalog: ['M4 5h7v6H4zM13 5h7v6h-7zM4 13h7v6H4zM13 13h7v6h-7z'],
  shield: ['M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z', 'M9 12l2 2 4-4'],
  tools: ['M14.5 6.5a3.5 3.5 0 0 0-4.6 4.4L4 16.8V20h3.2l5.9-5.9a3.5 3.5 0 0 0 4.4-4.6l-2.3 2.3-2.6-.5-.5-2.6z'],
  spark: ['M12 3l1.9 5.6L19.5 10l-5.6 1.9L12 17.5l-1.9-5.6L4.5 10l5.6-1.4z'],
  trash: ['M5 7h14M10 7V5h4v2M7 7l1 13h8l1-13'],
  user: ['M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8z', 'M4.5 20a7.5 7.5 0 0 1 15 0'],
  eye: ['M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z', 'M4 4l16 16'],
  sliders: ['M4 7h10M18 7h2M4 17h4M12 17h8', 'M16 5v4M10 15v4'],
  engine: ['M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z', 'M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9 7 7M17 17l2.1 2.1M4.9 19.1 7 17M17 7l2.1-2.1'],
  warn: ['M12 4 2.5 20h19z', 'M12 10v4.5M12 17.2v.3'],
};

/** One info block: icon + heading, a short paragraph, then its content. */
const info = (id: string, ico: string[], title: string, lead: string, ...body: Node[]) =>
  h('section', { class: 'hinfo', 'aria-labelledby': id },
    h('h2', { class: 'hinfo-t', id }, icon(ico), title),
    h('p', { class: 'hinfo-p' }, lead), ...body);
const points = (items: [string[], string, string][]) =>
  h('ul', { class: 'hpoints' }, ...items.map(([ico, t, b]) => h('li', {}, icon(ico), h('span', {}, h('strong', {}, `${t}: `), b))));

/** The big upload card at the top of home: choose or drop a file and it opens in the converter. */
function uploadCard(onFiles?: (files: FileList) => void, quota?: () => Promise<Quota>): HTMLElement {
  const input = h('input', { type: 'file', class: 'sr', tabindex: '-1', 'aria-hidden': 'true' });
  const pick = h('button', { class: 'btn hpick', type: 'button' }, icon(I.upload), 'Select file');
  const card = h('section', { class: 'hdrop', 'aria-labelledby': 'hdrop-t' },
    h('span', { class: 'hdrop-ico' }, icon(I.upload)),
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

const CATEGORIES: [string, string][] = [['document', 'Documents'], ['image', 'Images'], ['audio', 'Audio'], ['video', 'Video'], ['data', 'Spreadsheets & data']];
const COMMON: [string, string, string][] = [
  ['pdf', 'docx', 'editable Word document'],
  ['docx', 'pdf', 'print-ready PDF'],
  ['heic', 'jpg', 'iPhone photos that open anywhere'],
  ['mp4', 'mp3', 'the sound from a video'],
  ['xlsx', 'csv', 'plain data for any tool'],
];

/** Format catalog: a button per category with its count, that category's formats, and common conversions. */
function catalogBlock(load?: () => Promise<FormatsResponse>): HTMLElement {
  const cats = h('div', { class: 'hcats', role: 'group', 'aria-label': 'Format categories' });
  const label = h('p', { class: 'hlist-h' });
  const chips = h('ul', { class: 'hchips' });
  const common = h('ul', { class: 'hcommon' });
  const body = h('div', { class: 'hcat-body', hidden: true },
    h('div', { class: 'hcat-main' }, label, chips),
    h('div', { class: 'hcat-side' }, h('p', { class: 'hlist-h' }, 'Common conversions'), common));
  const blockEl = info('h-cat', I.catalog, 'Format catalog',
    'Documents, images, audio, video and spreadsheets. Pick a category to see every format we read.', cats, body);

  load?.().then(data => {
    const by = new Map<string, string[]>();
    for (const [id, f] of Object.entries(data.formats)) by.set(f.category, [...(by.get(f.category) ?? []), id]);
    const shown = CATEGORIES.filter(([c]) => by.get(c)?.length);
    if (!shown.length) return;
    const buttons = shown.map(([c, name]) => {
      const b = h('button', { class: 'hcat', type: 'button', 'aria-pressed': 'false' }, name, h('sup', {}, String(by.get(c)!.length)));
      b.addEventListener('click', () => show(c, name));
      return [c, b] as const;
    });
    const show = (c: string, name: string) => {
      for (const [k, b] of buttons) b.setAttribute('aria-pressed', String(k === c));
      const ids = by.get(c)!;
      label.textContent = `${name} · ${ids.length} formats`;
      chips.replaceChildren(...ids.map(id => h('li', {}, id.toUpperCase())));
    };
    cats.append(...buttons.map(([, b]) => b));
    common.replaceChildren(...COMMON.filter(([s, t]) => data.targets[s]?.includes(t)).map(([s, t, what]) =>
      h('li', {},
        h('a', { href: hashFor({ name: 'convert' }) },
          h('span', { class: 'pair' }, s.toUpperCase(), h('span', { class: 'arr', 'aria-hidden': 'true' }, ' → '), h('span', { class: 'sr' }, ' to '), t.toUpperCase())),
        h('span', { class: 'what' }, what))));
    show(shown[0]![0], shown[0]![1]);
    body.hidden = false;
  }, () => { /* the catalog keeps its heading and text */ });
  return blockEl;
}

/** Every PDF tool as a compact list of links, grouped. */
function toolsBlock(catalog: ToolsCatalog | null, state: 'loading' | 'ready' | 'failed', go: (r: Route) => void): HTMLElement {
  let body: HTMLElement;
  if (state === 'loading') {
    body = h('ul', { class: 'htools', 'aria-busy': 'true' }, ...Array.from({ length: 6 }, () => h('li', { class: 'skel' })));
  } else if (state === 'failed' || !catalog) {
    body = h('div', { class: 'tfail' },
      h('p', { role: 'status' }, "Couldn't load the PDF tools."),
      h('button', { class: 'btn ghost', type: 'button', onclick: () => go({ name: 'home' }) }, 'Try again'));
  } else {
    body = h('div', { class: 'htool-groups' }, ...catalog.groups.flatMap(g => {
      const tools = catalog.tools.filter(t => t.group === g.id);
      return tools.length
        ? [h('div', { class: 'htool-g' }, h('h3', { class: 'hlist-h' }, g.title),
          h('ul', { class: 'htools' }, ...tools.map(t => h('li', {}, h('a', { href: hashFor({ name: 'tool', id: t.id }), title: t.blurb }, t.title)))))]
        : [];
    }));
  }
  return info('h-tools', I.tools, 'PDF tools', 'Merge, split, compress, protect and more, each on its own simple page.', body);
}

export function renderHome(
  catalog: ToolsCatalog | null,
  state: 'loading' | 'ready' | 'failed',
  go: (r: Route) => void,
  deps: HomeDeps = {},
): HTMLElement {
  return h('div', { class: 'home' },
    h('section', { class: 'hero' },
      h('h1', { class: 'headline' }, 'Every file, ', h('em', {}, 'converted'), '.'),
      h('p', { class: 'sub' }, 'Documents, images, audio, video and PDFs. Free, private, right in your browser.')),
    uploadCard(deps.onFiles, deps.quota),
    h('div', { class: 'hgrid' },
      catalogBlock(deps.formats),
      info('h-priv', I.shield, 'Privacy', 'Your files are only used to make the file you asked for.',
        points([
          [I.trash, 'Automatic deletion', 'uploads are deleted as soon as they are converted, results shortly after'],
          [I.user, 'No account needed', '5 free conversions a day straight away; log in (free) for unlimited'],
          [I.eye, 'No tracking', 'no ads or analytics, and files are never sold or looked at'],
        ])),
      toolsBlock(catalog, state, go),
      info('h-qual', I.spark, 'Quality', 'Each format gets the settings that matter for it.',
        points([
          [I.sliders, 'Options per format', 'image quality, audio bitrate, GIF size and speed, PDF pages and resolution'],
          [I.engine, 'Proven engines', 'LibreOffice, Pandoc, FFmpeg and Ghostscript do the work'],
          [I.warn, 'Honest warnings', 'you are told before converting if a format will lose something'],
        ]))));
}
