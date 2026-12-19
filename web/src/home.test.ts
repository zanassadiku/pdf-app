import { describe, expect, it, vi } from 'vitest';
import { renderHome } from './home';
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
    expect([...el.querySelectorAll('h2')].map(h => h.textContent)).toEqual(['Convert', 'Organize', 'Edit & secure']);
    const links = [...el.querySelectorAll('a')];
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
