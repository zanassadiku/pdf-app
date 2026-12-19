import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createToolController } from './toolController';
import type { ToolApi } from './toolController';
import { compressTool, mergeTool, pdf, protectTool } from './toolFixtures';
import { addFiles, createToolStore, failed, jobUpdate, start, uploaded } from './toolState';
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

describe('savedText', () => {
  it('formats a gain and stays silent without one (the server warns instead)', async () => {
    const { savedText } = await import('./toolView');
    expect(savedText({ before: 4.2 * 1024 * 1024, after: 1.1 * 1024 * 1024 })).toBe('4.2 MB → 1.1 MB (74% smaller)');
    expect(savedText({ before: 1000, after: 1000 })).toBeNull();
    expect(savedText({})).toBeNull();
  });
});
