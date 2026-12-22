import { describe, expect, it, vi } from 'vitest';
import { renderHome, renderHowPage } from './home';
import { hashFor, parseHash } from './router';
import type { ToolsCatalog } from './tools-types';
import type { FormatsResponse } from './types';

const tool = (id: string, group: string, title = id) => ({ id, group, title, blurb: `${id} blurb`, accepts: ['pdf'], min_files: 1, max_files: 1, ordered: false, note: '', options: [] });
const catalog: ToolsCatalog = {
  groups: [{ id: 'organize', title: 'Organize' }, { id: 'edit', title: 'Edit & secure' }],
  tools: [tool('merge', 'organize'), tool('split', 'organize'), tool('protect', 'edit'), tool('evil', 'edit', '<img onerror=1>')],
  max_mb: 50,
};
const go = vi.fn();

const formats = {
  formats: {
    pdf: { category: 'document', mime: '', lossy: false }, docx: { category: 'document', mime: '', lossy: false },
    jpg: { category: 'image', mime: '', lossy: true }, heic: { category: 'image', mime: '', lossy: true },
    mp3: { category: 'audio', mime: '', lossy: true },
  },
  targets: { pdf: ['docx'], docx: ['pdf'], heic: ['jpg'] },
  warnings: {}, options: {}, max_mb: {},
} as unknown as FormatsResponse;
const flush = () => new Promise(r => setTimeout(r, 0));

describe('renderHome', () => {
  it('opens with a heading, then the upload card', () => {
    const el = renderHome(catalog, 'ready', go);
    expect(el.querySelectorAll('h1')).toHaveLength(1);
    expect(el.querySelector('.hdrop h2')!.textContent).toBe('Select your file to convert');
    expect(el.querySelector('.hdrop button')!.textContent).toBe('Select file');
  });
  it('has the four info blocks, each labelled by its heading', () => {
    const el = renderHome(catalog, 'ready', go);
    const blocks = [...el.querySelectorAll<HTMLElement>('.hgrid > section.hinfo')];
    expect(blocks.map(b => b.querySelector('h2')!.textContent)).toEqual(['Format catalog', 'Privacy', 'PDF tools', 'Quality']);
    for (const b of blocks) expect(el.querySelector(`#${b.getAttribute('aria-labelledby')}`)).not.toBeNull();
  });
  it('lists the PDF tools by group, in catalog order', () => {
    const el = renderHome(catalog, 'ready', go);
    expect([...el.querySelectorAll('.htool-g h3')].map(h => h.textContent)).toEqual(['Organize', 'Edit & secure']);
    expect([...el.querySelectorAll('.htools a')].map(a => a.getAttribute('href'))).toEqual(['#/t/merge', '#/t/split', '#/t/protect', '#/t/evil']);
  });
  it('renders hostile titles as text', () => {
    const el = renderHome(catalog, 'ready', go);
    expect(el.querySelector('img')).toBeNull();
    expect(el.textContent).toContain('<img onerror=1>');
  });
  it('skips groups with no tools', () => {
    const el = renderHome({ ...catalog, groups: [...catalog.groups, { id: 'empty', title: 'Empty' }] }, 'ready', go);
    expect(el.textContent).not.toContain('Empty');
  });
  it('loading shows busy placeholders while the upload card stays usable', () => {
    const el = renderHome(null, 'loading', go);
    expect(el.querySelectorAll('[aria-busy="true"]').length).toBeGreaterThan(0);
    expect(el.querySelector('.hdrop button')).not.toBeNull();
  });
  it('failed shows a status message and a Try again button that calls back', () => {
    const retry = vi.fn();
    const el = renderHome(null, 'failed', retry as never);
    expect(el.querySelector('[role="status"]')).not.toBeNull();
    [...el.querySelectorAll('button')].find(b => b.textContent === 'Try again')!.click();
    expect(retry).toHaveBeenCalledWith({ name: 'home' });
  });
  it('does not carry the explainer (it lives on #/how)', () => {
    expect(renderHome(catalog, 'ready', go).querySelector('section.about')).toBeNull();
  });
});

describe('home upload card', () => {
  // jsdom has no DataTransfer: a FileList-shaped stand-in is enough for the card.
  const files = (n: number) => Object.assign(Array.from({ length: n }, (_, i) => new File(['x'], `f${i}.pdf`)), { item: () => null }) as unknown as FileList;
  it('hands dropped files to the converter', () => {
    const onFiles = vi.fn();
    const card = renderHome(catalog, 'ready', go, { onFiles }).querySelector<HTMLElement>('.hdrop')!;
    const e = new Event('drop', { cancelable: true }) as DragEvent;
    Object.defineProperty(e, 'dataTransfer', { value: { files: files(1) } });
    card.dispatchEvent(e);
    expect(e.defaultPrevented).toBe(true);
    expect(onFiles).toHaveBeenCalledOnce();
  });
  it('Select file opens the file picker', () => {
    const el = renderHome(catalog, 'ready', go, { onFiles: vi.fn() });
    const input = el.querySelector<HTMLInputElement>('.hdrop input[type="file"]')!;
    const click = vi.spyOn(input, 'click').mockImplementation(() => undefined);
    el.querySelector<HTMLButtonElement>('.hdrop button')!.click();
    expect(click).toHaveBeenCalledOnce();
  });
  it('ignores an empty drop', () => {
    const onFiles = vi.fn();
    const card = renderHome(catalog, 'ready', go, { onFiles }).querySelector<HTMLElement>('.hdrop')!;
    card.dispatchEvent(new Event('drop', { cancelable: true }));
    expect(onFiles).not.toHaveBeenCalled();
  });
});

describe('format catalog', () => {
  it('shows a button per category with its count, and the first category\'s formats', async () => {
    const el = renderHome(catalog, 'ready', go, { formats: () => Promise.resolve(formats) });
    await flush();
    const cats = [...el.querySelectorAll<HTMLButtonElement>('.hcat')];
    expect(cats.map(b => b.textContent)).toEqual(['Documents2', 'Images2', 'Audio1']);
    expect(cats[0]!.getAttribute('aria-pressed')).toBe('true');
    expect([...el.querySelectorAll('.hchips li')].map(li => li.textContent)).toEqual(['PDF', 'DOCX']);
  });
  it('switches category on click', async () => {
    const el = renderHome(catalog, 'ready', go, { formats: () => Promise.resolve(formats) });
    await flush();
    el.querySelectorAll<HTMLButtonElement>('.hcat')[1]!.click();
    expect([...el.querySelectorAll('.hchips li')].map(li => li.textContent)).toEqual(['JPG', 'HEIC']);
    expect(el.querySelectorAll('.hcat')[0]!.getAttribute('aria-pressed')).toBe('false');
  });
  it('lists only common conversions the converter offers, linking to it', async () => {
    const el = renderHome(catalog, 'ready', go, { formats: () => Promise.resolve(formats) });
    await flush();
    const pairs = [...el.querySelectorAll<HTMLAnchorElement>('.hcommon a')];
    expect(pairs.map(a => a.textContent)).toEqual(['PDF →  to DOCX', 'DOCX →  to PDF', 'HEIC →  to JPG']);
    expect(pairs.every(a => a.getAttribute('href') === '#/convert')).toBe(true);
  });
  it('keeps its heading but hides the list if formats fail to load', async () => {
    const el = renderHome(catalog, 'ready', go, { formats: () => Promise.reject(new Error('down')) });
    await flush();
    expect(el.querySelector('#h-cat')!.textContent).toBe('Format catalog');
    expect(el.querySelector<HTMLElement>('.hcat-body')!.hidden).toBe(true);
  });
});

describe('explainer on the How it works page', () => {
  const about = (el: HTMLElement) => el.querySelector('section.about')!;
  it('explains how it works in three ordered steps', () => {
    const steps = [...about(renderHowPage(false)).querySelectorAll('ol.steps > li')];
    expect(steps.map(li => li.querySelector('.st-t')!.textContent)).toEqual(['Pick a tool', 'Drop your file', 'Download the result']);
  });
  it('lists the four reasons, including iPhone via Safari', () => {
    const a = about(renderHowPage(false));
    expect([...a.querySelectorAll('.why .tt')].map(t => t.textContent)).toEqual(['Free', 'Private', 'Every format', 'Works everywhere']);
    expect(a.textContent).toContain('Add to Home Screen');
  });
  it('labels its headings for screen readers', () => {
    const a = about(renderHowPage(false));
    expect([...a.querySelectorAll('h2')].map(h => h.textContent)).toEqual(['How it works', 'Why Convertly', 'Free account (optional)']);
    for (const s of a.querySelectorAll('section[aria-labelledby]')) {
      expect(a.querySelector(`#${s.getAttribute('aria-labelledby')}`)).not.toBeNull();
    }
  });
  it('shows Create account only to anonymous visitors', () => {
    expect(about(renderHowPage(false)).querySelector('a[href="#/signup"]')!.textContent).toBe('Create account');
    const inside = about(renderHowPage(true));
    expect(inside.querySelector('a[href="#/signup"]')).toBeNull();
    expect(inside.querySelector('a[href="#/account"]')!.textContent).toBe('Open my account');
  });
});

describe('How it works page', () => {
  it('has its own route', () => {
    expect(parseHash('#/how')).toEqual({ name: 'how' });
    expect(hashFor({ name: 'how' })).toBe('#/how');
  });
  it('has one h1, the explainer, and a link back to the tools', () => {
    const el = renderHowPage(false);
    expect(el.querySelectorAll('h1')).toHaveLength(1);
    expect(el.querySelector('h1')!.textContent).toBe('How Convertly works');
    expect(el.querySelector('section.about ol.steps')).not.toBeNull();
    expect(el.querySelector('a[href="#/signup"]')).not.toBeNull();
    expect(el.querySelector('.how-back a')!.getAttribute('href')).toBe('#/');
  });
  it('hides Create account when logged in', () => {
    expect(renderHowPage(true).querySelector('a[href="#/signup"]')).toBeNull();
  });
});
