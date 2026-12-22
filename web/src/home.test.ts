import { describe, expect, it, vi } from 'vitest';
import { renderHome, renderHowPage } from './home';
import { hashFor, parseHash } from './router';
import type { ToolsCatalog } from './tools-types';

const tool = (id: string, group: string, title = id) => ({ id, group, title, blurb: `${id} blurb`, accepts: ['pdf'], min_files: 1, max_files: 1, ordered: false, note: '', options: [] });
const catalog: ToolsCatalog = {
  groups: [{ id: 'organize', title: 'Organize' }, { id: 'edit', title: 'Edit & secure' }],
  tools: [tool('merge', 'organize'), tool('split', 'organize'), tool('protect', 'edit'), tool('evil', 'edit', '<img onerror=1>')],
  max_mb: 50,
};
const go = vi.fn();

describe('renderHome', () => {
  it('renders Convert first, then groups in catalog order', () => {
    const el = renderHome(catalog, 'ready', go);
    expect([...el.querySelectorAll('.tgroup h2')].map(h => h.textContent)).toEqual(['Convert', 'Organize', 'Edit & secure']);
    const links = [...el.querySelectorAll('.tgroup a')];
    expect(links.map(a => a.getAttribute('href'))).toEqual(['#/convert', '#/t/merge', '#/t/split', '#/t/protect', '#/t/evil']);
    expect(links[0]!.textContent).toContain('Convert');
    expect(links[0]!.textContent).toContain('Turn any file into another format.');
    expect(links[1]!.textContent).toContain('Merge'.slice(0, 0) + 'merge blurb');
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
  it('loading shows aria-busy placeholders (Convert stays usable)', () => {
    const el = renderHome(null, 'loading', go);
    expect(el.querySelectorAll('[aria-busy="true"]').length).toBeGreaterThan(0);
    expect(el.querySelector('a[href="#/convert"]')).not.toBeNull();
  });
  it('failed shows a status message and a Try again button that calls back', () => {
    const retry = vi.fn();
    const el = renderHome(null, 'failed', retry as never);
    expect(el.querySelector('[role="status"]')).not.toBeNull();
    const btn = [...el.querySelectorAll('button')].find(b => b.textContent === 'Try again')!;
    btn.click();
    expect(retry).toHaveBeenCalledWith({ name: 'home' });
  });
});

describe('home extras', () => {
  it('no longer carries the explainer (it lives on #/how)', () => {
    for (const [c, s] of [[catalog, 'ready'], [null, 'loading'], [null, 'failed']] as const) {
      expect(renderHome(c, s, go).querySelector('section.about')).toBeNull();
    }
  });
  it('format chips open the converter; only one copy is reachable by keyboard and screen readers', () => {
    const chips = [...renderHome(catalog, 'ready', go).querySelectorAll<HTMLAnchorElement>('.flow a.fchip')];
    expect(chips.length).toBeGreaterThan(0);
    expect(chips.every(a => a.getAttribute('href') === '#/convert')).toBe(true);
    const reachable = chips.filter(a => a.getAttribute('aria-hidden') !== 'true');
    expect(reachable.map(a => a.textContent)).toEqual(['PDF', 'DOCX', 'JPG', 'PNG', 'MP3', 'MP4', 'XLSX', 'CSV', 'EPUB', 'TXT', 'HTML', 'WEBP']);
    expect(reachable.every(a => !a.hasAttribute('tabindex') && a.getAttribute('aria-label') === `Convert ${a.textContent} files`)).toBe(true);
    expect(chips.filter(a => a.getAttribute('aria-hidden') === 'true').every(a => a.getAttribute('tabindex') === '-1')).toBe(true);
    expect(renderHome(catalog, 'ready', go).querySelector('.flow[aria-hidden]')).toBeNull();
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
