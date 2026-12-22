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

describe('about section', () => {
  const about = (el: HTMLElement) => el.querySelector('section.about')!;
  it('comes after the tools in every state', () => {
    for (const [c, s] of [[catalog, 'ready'], [null, 'loading'], [null, 'failed']] as const) {
      const el = renderHome(c, s, go);
      expect(el.lastElementChild).toBe(about(el));
    }
  });
  it('explains how it works in three ordered steps', () => {
    const steps = [...about(renderHome(catalog, 'ready', go)).querySelectorAll('ol.steps > li')];
    expect(steps.map(li => li.querySelector('.st-t')!.textContent)).toEqual(['Pick a tool', 'Drop your file', 'Download the result']);
  });
  it('lists the four reasons, including iPhone via Safari', () => {
    const a = about(renderHome(catalog, 'ready', go));
    expect([...a.querySelectorAll('.why .tt')].map(t => t.textContent)).toEqual(['Free', 'Private', 'Every format', 'Works everywhere']);
    expect(a.textContent).toContain('Add to Home Screen');
  });
  it('labels its headings for screen readers', () => {
    const a = about(renderHome(catalog, 'ready', go));
    expect([...a.querySelectorAll('h2')].map(h => h.textContent)).toEqual(['How it works', 'Why Convertly', 'Free account (optional)']);
    for (const s of a.querySelectorAll('section[aria-labelledby]')) {
      expect(a.querySelector(`#${s.getAttribute('aria-labelledby')}`)).not.toBeNull();
    }
  });
  it('shows Create account only to anonymous visitors', () => {
    const anon = about(renderHome(catalog, 'ready', go));
    expect(anon.querySelector('a[href="#/signup"]')!.textContent).toBe('Create account');
    const inside = about(renderHome(catalog, 'ready', go, true));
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
