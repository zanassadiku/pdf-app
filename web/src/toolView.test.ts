import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createToolController } from './toolController';
import type { ToolApi } from './toolController';
import { compressTool, mergeTool, organizeTool, pdf, protectTool, removePagesTool, rotateTool } from './toolFixtures';
import { addFiles, createToolStore, failed, jobUpdate, setPreview, start, uploaded } from './toolState';
import type { ToolInfo } from './tools-types';
import type { ToolState } from './toolState';
import { createToolView } from './toolView';
import type { JobStatus } from './types';

const api = (): ToolApi => ({
  uploadTool: vi.fn(() => ({ promise: new Promise<{ job_id: string }>(() => {}), abort: vi.fn() })),
  fetchJob: vi.fn(),
  watchJob: vi.fn(() => vi.fn()),
});
const job = (p: Partial<JobStatus>): JobStatus => ({
  id: 'j1', status: 'processing', progress: 0, source_format: 'pdf', target_format: 'pdf', warnings: [], error: '', ...p,
});

let root: HTMLElement;
beforeEach(() => {
  document.body.replaceChildren();
  root = document.createElement('div');
  document.body.append(root);
});

let listeners: Array<(s: ToolState, prev: ToolState) => void> = [];
function mount(tool: ToolInfo) {
  const store = createToolStore(tool);
  const subscribe = store.subscribe;
  listeners = [];
  store.subscribe = fn => { listeners.push(fn); return subscribe(fn); };
  const ctl = createToolController(store, api());
  const view = createToolView(root, ctl, store);
  return { store, ctl, view };
}
const runBtn = () => root.querySelector<HTMLButtonElement>('button.run')!;
const fileInput = () => root.querySelector<HTMLInputElement>('input[type="file"]')!;
const status = () => root.querySelector<HTMLElement>('.tstatus')!;

describe('createToolView', () => {
  it('renders the header: title as h1, blurb, and the note', () => {
    mount(compressTool);
    expect(root.querySelector('h1')!.textContent).toBe('Compress PDF');
    expect(root.querySelector('.sub')!.textContent).toBe(compressTool.blurb);
    expect(root.querySelector('.tnote')!.textContent).toBe('Compression re-encodes images.');
  });

  it('merge-like tool: Run disabled with one file, enabled with two', () => {
    const { ctl } = mount(mergeTool);
    expect(runBtn().textContent).toBe('Merge PDF');
    expect(runBtn().disabled).toBe(true);
    ctl.addFiles([pdf('a.pdf')]);
    expect(runBtn().disabled).toBe(true);
    expect(root.querySelectorAll('li .fname')).toHaveLength(1);
    ctl.addFiles([pdf('b.pdf')]);
    expect(runBtn().disabled).toBe(false);
    expect([...root.querySelectorAll('li .fname')].map(n => n.textContent)).toEqual(['a.pdf', 'b.pdf']);
  });

  it('file input: multiple and accept from the tool', () => {
    mount(mergeTool);
    expect(fileInput().multiple).toBe(true);
    expect(fileInput().accept).toBe('application/pdf,.pdf');
    root.replaceChildren();
    mount(compressTool);
    expect(fileInput().multiple).toBe(false);
    root.replaceChildren();
    mount({ ...compressTool, accepts: ['pdf', 'image'] });
    expect(fileInput().accept).toBe('application/pdf,.pdf,image/*');
    root.replaceChildren();
    mount({ ...compressTool, accepts: ['html'] });
    expect(fileInput().accept).toBe('.html,.htm');
  });

  it('choosing files through the input adds them', () => {
    const { store } = mount(mergeTool);
    const input = fileInput();
    Object.defineProperty(input, 'files', { value: [pdf('a.pdf'), pdf('b.pdf')], configurable: true });
    input.dispatchEvent(new Event('change'));
    expect(store.get().files.map(f => f.name)).toEqual(['a.pdf', 'b.pdf']);
  });

  it('Run starts the tool', () => {
    const { store, ctl } = mount(compressTool);
    ctl.addFiles([pdf('a.pdf')]);
    runBtn().click();
    expect(store.get().phase).toBe('uploading');
    expect(root.querySelector('.scene')).not.toBeNull();
    expect(root.querySelector('[role="progressbar"]')).not.toBeNull();
  });

  it('shows the options form with the password field', () => {
    const { ctl } = mount(protectTool);
    ctl.addFiles([pdf('a.pdf')]);
    expect(root.querySelector('input[type="password"]')).not.toBeNull();
    expect(runBtn().disabled).toBe(true);
  });

  it('done: download link with the URL and the compress before/after text', () => {
    const { store } = mount(compressTool);
    store.dispatch(addFiles([pdf('a.pdf')]));
    store.dispatch(start());
    store.dispatch(uploaded('j1'));
    store.dispatch(jobUpdate(job({
      status: 'done', progress: 100, download_url: '/api/jobs/j1/download',
      meta: { before: 4.2 * 1024 * 1024, after: 1.1 * 1024 * 1024 }, warnings: ['Some images were re-encoded.'],
    })));
    const link = root.querySelector<HTMLAnchorElement>('a.dl')!;
    expect(link.getAttribute('href')).toBe('/api/jobs/j1/download');
    expect(link.hasAttribute('download')).toBe(true);
    expect(root.querySelector('.saved')!.textContent).toBe('4.2 MB → 1.1 MB (74% smaller)');
    expect(root.querySelector('.warn li')!.textContent).toBe('Some images were re-encoded.');
    expect(status().textContent).toContain('ready');
    const again = [...root.querySelectorAll('button')].find(b => b.textContent === 'Start again')!;
    again.click();
    expect(store.get().phase).toBe('choosing');
  });

  it('failure is announced once, through the status region only', async () => {
    const { store } = mount(compressTool);
    store.dispatch(addFiles([pdf('a.pdf')]));
    store.dispatch(start());
    const spy = vi.fn();
    new MutationObserver(spy).observe(status(), { childList: true, characterData: true, subtree: true });
    store.dispatch(failed('That PDF is damaged.'));
    expect(status().textContent).toBe('That PDF is damaged.');
    expect(root.querySelectorAll('[role="alert"]')).toHaveLength(0);
    const visible = root.querySelector('.fail')!;
    expect(visible.textContent).toBe('That PDF is damaged.');
    expect(visible.closest('[role="status"], [aria-live]')).toBeNull();
    await new Promise(r => setTimeout(r, 0)); // mutation records are delivered asynchronously
    const writes = spy.mock.calls.length;
    expect(writes).toBeGreaterThan(0); // the failure itself was written
    // A later re-render while still failed (a fresh state object, same phase) must not write to the region again.
    const cur = store.get();
    expect(listeners.length).toBeGreaterThan(0);
    for (const fn of listeners) fn({ ...cur }, cur);
    await new Promise(r => setTimeout(r, 0));
    expect(spy.mock.calls.length).toBe(writes);
    expect(status().textContent).toBe('That PDF is damaged.');
  });

  it('a retry button appears on failure and goes back to ready', () => {
    const { store } = mount(compressTool);
    store.dispatch(addFiles([pdf('a.pdf')]));
    store.dispatch(start());
    store.dispatch(failed('Nope.'));
    [...root.querySelectorAll('button')].find(b => b.textContent === 'Try again')!.click();
    expect(store.get().phase).toBe('ready');
    expect(runBtn().disabled).toBe(false);
  });

  it('file names are text, never markup', () => {
    const { ctl } = mount(mergeTool);
    ctl.addFiles([pdf('<b>x</b>.pdf')]);
    expect(root.querySelector('li .fname')!.textContent).toBe('<b>x</b>.pdf');
    expect(root.querySelector('li b')).toBeNull();
  });

  it('shows the max-files note', () => {
    const { ctl } = mount(mergeTool);
    ctl.addFiles(['1', '2', '3', '4'].map(n => pdf(`${n}.pdf`)));
    expect(root.querySelector('.fnote')!.textContent).toBe('Only 3 files allowed — extra files were ignored.');
  });

  it('destroy removes the paste listener and resets the controller', () => {
    const { store, view } = mount(compressTool);
    const paste = (name: string) => {
      const e = new Event('paste') as Event & { clipboardData: unknown };
      Object.defineProperty(e, 'clipboardData', { value: { files: [pdf(name)] } });
      document.dispatchEvent(e);
    };
    paste('a.pdf');
    expect(store.get().files.map(f => f.name)).toEqual(['a.pdf']); // pasting works while mounted
    view.destroy();
    expect(store.get().files).toEqual([]);
    paste('b.pdf');
    expect(store.get().files).toEqual([]); // and is ignored after destroy
  });

  it.each([false, true])('no password is left in the DOM once the job is done (revealed: %s)', revealed => {
    const { store, ctl } = mount(protectTool);
    ctl.addFiles([pdf('a.pdf')]);
    const input = () => root.querySelector<HTMLInputElement>('input[name="password"]');
    input()!.value = 'hunter2';
    input()!.dispatchEvent(new Event('input'));
    if (revealed) root.querySelector<HTMLButtonElement>('button.reveal')!.click();
    expect(input()!.type).toBe(revealed ? 'text' : 'password');
    store.dispatch(start());
    store.dispatch(uploaded('j1'));
    store.dispatch(jobUpdate(job({ status: 'done', download_url: '/d' })));
    expect(root.textContent).not.toContain('hunter2');
    const left = [...root.querySelectorAll('input')].filter(i => i.value === 'hunter2');
    expect(left).toHaveLength(0);
    expect(input()?.value ?? '').toBe('');
    // Start again shows an empty, hidden password field.
    [...root.querySelectorAll('button')].find(b => b.textContent === 'Start again')!.click();
    expect(input()!.value).toBe('');
    expect(input()!.type).toBe('password');
  });

  it('after a failure, Try again brings the password back (kept in memory only for the retry)', () => {
    const { store, ctl } = mount(protectTool);
    ctl.addFiles([pdf('a.pdf')]);
    ctl.setOption('password', 'pw');
    store.dispatch(start());
    expect(root.querySelector('input[name="password"]')).toBeNull(); // not in the DOM while busy
    store.dispatch(failed('Nope.'));
    expect(root.querySelector('input[name="password"]')).toBeNull();
    [...root.querySelectorAll('button')].find(b => b.textContent === 'Try again')!.click();
    expect(root.querySelector<HTMLInputElement>('input[name="password"]')!.value).toBe('pw');
  });
});

describe('page picker on the page tools', () => {
  const ready = (pageCount: number, rendered = pageCount) => setPreview({ status: 'ready', jobId: 't1', pageCount, rendered });
  const tile = (n: number) => root.querySelector<HTMLElement>(`.pgrid [data-page="${n}"]`)!;
  const input = (name: string) => root.querySelector<HTMLInputElement>(`input[name="${name}"]`)!;
  const type = (name: string, value: string) => {
    input(name).value = value;
    input(name).dispatchEvent(new Event('input'));
  };

  it('shows a loading line, then the picker; picking pages fills the typed field and enables Run', () => {
    const { store, ctl } = mount(removePagesTool);
    ctl.addFiles([pdf('a.pdf')]);
    expect(root.querySelector('.pgnote')!.textContent).toBe('Loading page previews…');
    expect(root.querySelector('.pgrid')).toBeNull();
    store.dispatch(ready(12));
    expect(root.querySelectorAll('.pgrid button.pgbtn')).toHaveLength(12);
    expect(tile(12).querySelector('img')!.getAttribute('src')).toBe('/api/jobs/t1/pages/12');
    expect(runBtn().disabled).toBe(true);
    tile(2).querySelector('button')!.click();
    tile(4).querySelector('button')!.click();
    expect(store.get().options.pages).toBe('2,4');
    expect(input('pages').value).toBe('2,4');
    expect(runBtn().disabled).toBe(false);
    // the typed field stays visible as the fallback
    expect(input('pages').closest('[hidden]')).toBeNull();
  });

  it('typing a valid spec updates the selection; an invalid one leaves it alone', () => {
    const { store, ctl } = mount(removePagesTool);
    ctl.addFiles([pdf('a.pdf')]);
    store.dispatch(ready(6));
    type('pages', '1-3');
    const pressed = () => [...root.querySelectorAll('.pgrid button.pgbtn[aria-pressed="true"]')].map(b => Number(b.closest<HTMLElement>('[data-page]')!.dataset.page));
    expect(pressed()).toEqual([1, 2, 3]);
    type('pages', '1-3,');
    expect(pressed()).toEqual([1, 2, 3]);
    type('pages', '5-');
    expect(pressed()).toEqual([5, 6]);
    expect(store.get().options.pages).toBe('5-'); // the typed text is sent as typed
  });

  it('typed text entered before the previews arrive becomes the initial selection', () => {
    const { store, ctl } = mount(removePagesTool);
    ctl.addFiles([pdf('a.pdf')]);
    type('pages', '2');
    store.dispatch(ready(3));
    expect(tile(2).querySelector('button')!.getAttribute('aria-pressed')).toBe('true');
  });

  it('a failed preview hides the picker and keeps the typed field, with a note', () => {
    const { store, ctl } = mount(removePagesTool);
    ctl.addFiles([pdf('a.pdf')]);
    store.dispatch(setPreview({ status: 'failed' }));
    expect(root.querySelector('.pgrid')).toBeNull();
    expect(root.querySelector('.pgnote')!.textContent).toBe("Previews aren't available for this file.");
    type('pages', '1');
    expect(runBtn().disabled).toBe(false);
  });

  it('pages beyond the rendered count are placeholders, never requested', () => {
    const { store, ctl } = mount(removePagesTool);
    ctl.addFiles([pdf('a.pdf')]);
    store.dispatch(ready(250, 200));
    expect(root.querySelectorAll('.pgrid img')).toHaveLength(200);
    expect(tile(201).querySelector('img')).toBeNull();
    const srcs = [...root.querySelectorAll('.pgrid img')].map(i => Number(i.getAttribute('src')!.split('/').pop()));
    expect(Math.max(...srcs)).toBe(200);
  });

  it('organize fills order and rotations with the original page numbers', () => {
    const { store, ctl } = mount(organizeTool);
    ctl.addFiles([pdf('a.pdf')]);
    store.dispatch(ready(5));
    const act = (n: number, a: string) => tile(n).querySelector<HTMLButtonElement>(`button[data-act="${a}"]`)!;
    act(1, 'later').click();
    act(4, 'del').click();
    act(5, 'rl').click();
    act(1, 'rr').click();
    expect(store.get().options).toMatchObject({ order: '2,1,3,5', rotations: '1:90,5:-90' });
    expect(input('order').value).toBe('2,1,3,5');
    expect(input('rotations').value).toBe('1:90,5:-90');
    type('rotations', '2:180');
    expect(tile(2).querySelector('img')!.classList.contains('rot-180')).toBe(true);
    expect(tile(1).querySelector('img')!.className).not.toMatch(/rot-/);
    type('order', '');
    expect([...root.querySelectorAll('.pgrid .pg:not(.deleted)')].map(li => Number((li as HTMLElement).dataset.page))).toEqual([1, 2, 3, 4, 5]);
  });

  it('swapping the file starts the new picker full and clears the typed fields', () => {
    const { store, ctl } = mount(organizeTool);
    ctl.addFiles([pdf('a.pdf')]);
    store.dispatch(ready(3));
    type('order', '3,1,2');
    type('rotations', '1:90');
    ctl.addFiles([pdf('b.pdf')]);
    expect(store.get().options).toEqual({ order: '', rotations: '' });
    expect(input('order').value).toBe('');
    expect(input('rotations').value).toBe('');
    store.dispatch(setPreview({ status: 'ready', jobId: 't2', pageCount: 4, rendered: 4 }));
    const kept = [...root.querySelectorAll('.pgrid .pg:not(.deleted)')].map(li => Number((li as HTMLElement).dataset.page));
    expect(kept).toEqual([1, 2, 3, 4]);
    expect(root.querySelector('.pgrid img[class*="rot-"]')).toBeNull();
  });

  it('rotate with nothing selected says every page will turn', () => {
    const { store, ctl } = mount(rotateTool);
    ctl.addFiles([pdf('a.pdf')]);
    store.dispatch(ready(3));
    expect(root.querySelector('.pgsum')!.textContent).toBe('All pages will turn');
    tile(2).querySelector('button')!.click();
    expect(root.querySelector('.pgsum')!.textContent).toBe('1 of 3 selected');
  });

  it('removing the file removes the picker; other tools never show one', () => {
    const { store, ctl } = mount(removePagesTool);
    ctl.addFiles([pdf('a.pdf')]);
    store.dispatch(ready(3));
    ctl.removeFile(0);
    expect(root.querySelector('.pgrid')).toBeNull();
    expect(root.querySelector('.pgnote')).toBeNull();
    root.replaceChildren();
    const c = mount(compressTool);
    c.ctl.addFiles([pdf('a.pdf')]);
    expect(root.querySelector('.pgblock')).toBeNull();
  });

  it('after destroy, picker clicks are ignored', () => {
    const { store, ctl, view } = mount(removePagesTool);
    ctl.addFiles([pdf('a.pdf')]);
    store.dispatch(ready(3));
    const b = tile(2).querySelector('button')!;
    view.destroy();
    b.click();
    expect(store.get().options.pages).toBeUndefined();
  });
});

describe('savedText', () => {
  it('formats a gain and stays silent without one (the server warns instead)', async () => {
    const { savedText } = await import('./toolView');
    expect(savedText({ before: 4.2 * 1024 * 1024, after: 1.1 * 1024 * 1024 })).toBe('4.2 MB → 1.1 MB (74% smaller)');
    expect(savedText({ before: 1000, after: 1000 })).toBeNull();
    expect(savedText({})).toBeNull();
  });
});
