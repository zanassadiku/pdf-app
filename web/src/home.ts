import { h } from './dom';
import { hashFor, type Route } from './router';
import type { ToolsCatalog } from './tools-types';

const FORMATS = ['PDF', 'DOCX', 'JPG', 'PNG', 'MP3', 'MP4', 'XLSX', 'CSV', 'EPUB', 'TXT', 'HTML', 'WEBP'];
/** Decorative marquee of format chips; the list is doubled so the loop is seamless. */
const rail = (dir: 'l' | 'r') =>
  h('div', { class: `flow-rail ${dir}` },
    h('div', { class: 'flow-track' }, ...[...FORMATS, ...FORMATS].map(f => h('span', { class: 'fchip' }, f))));
const flow = () =>
  h('div', { class: 'flow', 'aria-hidden': 'true' }, rail('l'), h('span', { class: 'flow-mid' }, '→'), rail('r'));

const card = (route: Route, title: string, blurb: string, i: number) => {
  const a = h('a', { class: 'tcard', href: hashFor(route) }, h('span', { class: 'tt' }, title), h('span', { class: 'tb' }, blurb));
  a.style.setProperty('--i', String(i));
  return a;
};
const section = (title: string, cards: HTMLElement[]) =>
  h('section', { class: 'tgroup' }, h('h2', { class: 'lede' }, title), h('div', { class: 'tgrid' }, ...cards));

export function renderHome(
  catalog: ToolsCatalog | null,
  state: 'loading' | 'ready' | 'failed',
  go: (r: Route) => void,
): HTMLElement {
  const root = h('div', { class: 'home' });
  root.append(
    h('section', { class: 'hero' },
      h('h1', { class: 'headline' }, 'Every PDF tool, ', h('em', {}, 'beautifully'), ' simple.'),
      h('p', { class: 'sub' }, 'Merge, split, compress, convert and more. Free, no account, and gone from the server within the hour.'),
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
