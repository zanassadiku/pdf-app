import { describe, expect, it, vi } from 'vitest';
import { ApiError } from './api';
import { createToolController } from './toolController';
import type { ToolApi } from './toolController';
import { compressTool, mergeTool, organizeTool, pdf, protectTool, removePagesTool } from './toolFixtures';
import { createToolStore } from './toolState';
import type { ToolInfo } from './tools-types';
import type { JobStatus } from './types';

const flush = () => new Promise(r => setTimeout(r, 0));
const job = (p: Partial<JobStatus>): JobStatus => ({
  id: 'j1', status: 'processing', progress: 0, source_format: 'pdf', target_format: 'pdf', warnings: [], error: '', ...p,
});

function fakeApi() {
  const uploads: Array<{ toolId: string; files: File[]; options: Record<string, unknown>; progress: (p: number) => void; ok: (v: { job_id: string }) => void; fail: (e: unknown) => void; abort: ReturnType<typeof vi.fn> }> = [];
  const watches: Array<{ id: string; update: (j: JobStatus) => void; lost: (m: string) => void; stop: ReturnType<typeof vi.fn> }> = [];
  const api: ToolApi = {
    uploadTool(toolId, files, options, progress) {
      const abort = vi.fn();
      let ok!: (v: { job_id: string }) => void, fail!: (e: unknown) => void;
      const promise = new Promise<{ job_id: string }>((a, b) => { ok = a; fail = b; });
      uploads.push({ toolId, files, options, progress, ok, fail, abort });
      return { promise, abort };
    },
    fetchJob: vi.fn(),
    watchJob(id, update, lost) {
      const stop = vi.fn();
      watches.push({ id, update, lost, stop });
      return stop;
    },
  };
  return { api, uploads, watches };
}

function setup(tool: ToolInfo) {
  const store = createToolStore(tool);
  const f = fakeApi();
  return { store, ctl: createToolController(store, f.api), ...f };
}

describe('createToolController', () => {
  it('start uploads the files in order with the options, then follows the job to done', async () => {
    const { store, ctl, uploads, watches } = setup(mergeTool);
    const [a, b] = [pdf('a.pdf'), pdf('b.pdf')];
    ctl.addFiles([a!, b!]);
    ctl.moveFile(1, 0);
    ctl.start();
    expect(store.get().phase).toBe('uploading');
    expect(uploads).toHaveLength(1);
    expect(uploads[0]!.toolId).toBe('merge');
    expect(uploads[0]!.files).toEqual([b, a]);
    uploads[0]!.progress(55);
    expect(store.get().progress).toBe(55);
    uploads[0]!.ok({ job_id: 'j1' });
    await flush();
    expect(store.get()).toMatchObject({ phase: 'converting', jobId: 'j1' });
    expect(watches[0]!.id).toBe('j1');
    watches[0]!.update(job({ progress: 50 }));
    expect(store.get().progress).toBe(50);
    watches[0]!.update(job({ status: 'done', progress: 100, download_url: '/api/jobs/j1/download' }));
    expect(store.get()).toMatchObject({ phase: 'done', downloadUrl: '/api/jobs/j1/download' });
  });

  it('sends option values and drops empty ones', () => {
    const { ctl, uploads } = setup(protectTool);
    ctl.addFiles([pdf('a.pdf')]);
    ctl.setOption('password', 's3cret');
    ctl.start();
    expect(uploads[0]!.options).toEqual({ password: 's3cret' });
    const c = setup(compressTool);
    c.ctl.addFiles([pdf('a.pdf')]);
    c.ctl.start();
    expect(c.uploads[0]!.options).toEqual({ level: 'recommended' });
  });

  it('start does nothing unless ready', () => {
    const { ctl, uploads } = setup(mergeTool);
    ctl.addFiles([pdf('a.pdf')]);
    ctl.start();
    expect(uploads).toHaveLength(0);
  });

  it('an upload failure shows the server detail', async () => {
    const { store, ctl, uploads } = setup(compressTool);
    ctl.addFiles([pdf('a.pdf')]);
    ctl.start();
    uploads[0]!.fail(new ApiError(422, 'That PDF is password protected.'));
    await flush();
    expect(store.get()).toMatchObject({ phase: 'failed', error: 'That PDF is password protected.' });
  });

  it('a lost job stream fails with its message', async () => {
    const { store, ctl, uploads, watches } = setup(compressTool);
    ctl.addFiles([pdf('a.pdf')]);
    ctl.start();
    uploads[0]!.ok({ job_id: 'j1' });
    await flush();
    watches[0]!.lost('This conversion has expired.');
    expect(store.get()).toMatchObject({ phase: 'failed', error: 'This conversion has expired.' });
  });

  it('stale callbacks after reset are ignored; reset aborts the upload', async () => {
    const { store, ctl, uploads, watches } = setup(compressTool);
    ctl.addFiles([pdf('a.pdf')]);
    ctl.start();
    ctl.reset();
    expect(uploads[0]!.abort).toHaveBeenCalled();
    uploads[0]!.progress(80);
    uploads[0]!.ok({ job_id: 'j1' });
    await flush();
    expect(watches).toHaveLength(0);
    expect(store.get().phase).toBe('choosing');
    expect(store.get().files).toEqual([]);
  });

  it('reset while converting stops watching and ignores late updates', async () => {
    const { store, ctl, uploads, watches } = setup(compressTool);
    ctl.addFiles([pdf('a.pdf')]);
    ctl.start();
    uploads[0]!.ok({ job_id: 'j1' });
    await flush();
    ctl.reset();
    expect(watches[0]!.stop).toHaveBeenCalled();
    watches[0]!.update(job({ status: 'done', download_url: '/x' }));
    expect(store.get().phase).toBe('choosing');
  });

  it('retry only from failed, keeping files and options', async () => {
    const { store, ctl, uploads } = setup(protectTool);
    ctl.addFiles([pdf('a.pdf')]);
    ctl.setOption('password', 'pw');
    ctl.retry();
    expect(store.get().phase).toBe('ready');
    ctl.start();
    ctl.retry();
    expect(store.get().phase).toBe('uploading');
    uploads[0]!.fail(new ApiError(500, 'Boom.'));
    await flush();
    ctl.retry();
    expect(store.get()).toMatchObject({ phase: 'ready', options: { password: 'pw' } });
    expect(store.get().files).toHaveLength(1);
  });

  it('a single-file tool replaces its file when another is chosen', () => {
    const { store, ctl } = setup(compressTool);
    const [a, b] = [pdf('a.pdf'), pdf('b.pdf')];
    ctl.addFiles([a!]);
    ctl.addFiles([b!]);
    expect(store.get().files).toEqual([b]);
    expect(store.get().fileNote).toBeNull();
  });

  describe('page previews (thumbnails job)', () => {
    it('choosing a PDF on remove-pages starts a thumbnails job with no options and records the result', async () => {
      const { store, ctl, uploads, watches } = setup(removePagesTool);
      ctl.addFiles([pdf('a.pdf')]);
      expect(uploads).toHaveLength(1);
      expect(uploads[0]).toMatchObject({ toolId: 'thumbnails', options: {} });
      expect(uploads[0]!.files.map(f => f.name)).toEqual(['a.pdf']);
      expect(store.get().preview).toEqual({ status: 'loading' });
      expect(store.get().phase).toBe('choosing'); // the preview never blocks the tool
      uploads[0]!.ok({ job_id: 't1' });
      await flush();
      expect(watches[0]!.id).toBe('t1');
      watches[0]!.update(job({ id: 't1', status: 'done', meta: { page_count: 12, rendered: 12 } }));
      expect(store.get().preview).toEqual({ status: 'ready', jobId: 't1', pageCount: 12, rendered: 12 });
    });

    it('a failed upload leaves the tool usable: typed pages still run', async () => {
      const { store, ctl, uploads } = setup(removePagesTool);
      ctl.addFiles([pdf('a.pdf')]);
      uploads[0]!.fail(new ApiError(422, 'That PDF is password protected.'));
      await flush();
      expect(store.get().preview).toEqual({ status: 'failed' });
      expect(store.get().error).toBeNull();
      ctl.setOption('pages', '2,4');
      ctl.start();
      expect(uploads[1]).toMatchObject({ toolId: 'remove-pages', options: { pages: '2,4' } });
    });

    it('a failed or lost thumbnails job, or a bad meta, is a failed preview', async () => {
      for (const end of ['failed', 'lost', 'badmeta'] as const) {
        const { store, ctl, uploads, watches } = setup(removePagesTool);
        ctl.addFiles([pdf('a.pdf')]);
        uploads[0]!.ok({ job_id: 't1' });
        await flush();
        if (end === 'failed') watches[0]!.update(job({ status: 'failed', error: 'Encrypted.' }));
        else if (end === 'lost') watches[0]!.lost('gone');
        else watches[0]!.update(job({ status: 'done', meta: { page_count: 'x' } }));
        expect(store.get().preview).toEqual({ status: 'failed' });
        expect(store.get().phase).toBe('choosing');
      }
    });

    it('rendered is capped at 200 and at the page count', async () => {
      const { store, ctl, uploads, watches } = setup(removePagesTool);
      ctl.addFiles([pdf('a.pdf')]);
      uploads[0]!.ok({ job_id: 't1' });
      await flush();
      watches[0]!.update(job({ status: 'done', meta: { page_count: 500, rendered: 900 } }));
      expect(store.get().preview).toMatchObject({ pageCount: 500, rendered: 200 });
    });

    it('other tools never ask for previews', () => {
      const { ctl, uploads } = setup(compressTool);
      ctl.addFiles([pdf('a.pdf')]);
      expect(uploads).toHaveLength(0);
    });

    it('swapping the file abandons the old preview: its late callbacks are ignored', async () => {
      const { store, ctl, uploads, watches } = setup(organizeTool);
      ctl.addFiles([pdf('a.pdf')]);
      uploads[0]!.ok({ job_id: 't1' });
      await flush();
      ctl.addFiles([pdf('b.pdf')]);
      expect(watches[0]!.stop).toHaveBeenCalled();
      expect(uploads[1]!.toolId).toBe('thumbnails');
      expect(uploads[1]!.files.map(f => f.name)).toEqual(['b.pdf']);
      watches[0]!.update(job({ status: 'done', meta: { page_count: 3, rendered: 3 } }));
      expect(store.get().preview).toEqual({ status: 'loading' });
      ctl.removeFile(0);
      expect(uploads[1]!.abort).toHaveBeenCalled();
      expect(store.get().preview).toEqual({ status: 'none' });
      uploads[1]!.ok({ job_id: 't2' });
      await flush();
      expect(watches).toHaveLength(1);
    });

    it('swapping the file resets the picker-owned options (organize: order and rotations)', () => {
      const { store, ctl } = setup(organizeTool);
      ctl.addFiles([pdf('a.pdf')]);
      ctl.setOption('order', '3,1,2');
      ctl.setOption('rotations', '1:90');
      ctl.addFiles([pdf('b.pdf')]);
      expect(store.get().options).toEqual({ order: '', rotations: '' });
    });

    it('swapping or removing the file resets pages; typed pages before any file are kept', () => {
      const { store, ctl } = setup(removePagesTool);
      ctl.setOption('pages', '2');
      ctl.addFiles([pdf('a.pdf')]);
      expect(store.get().options.pages).toBe('2');
      ctl.addFiles([pdf('b.pdf')]);
      expect(store.get().options.pages).toBeUndefined();
      ctl.setOption('pages', '1-3');
      ctl.removeFile(0);
      expect(store.get().options.pages).toBeUndefined();
    });

    it('destroy stops the preview job and ignores its callbacks', async () => {
      const { store, ctl, uploads, watches } = setup(removePagesTool);
      ctl.addFiles([pdf('a.pdf')]);
      uploads[0]!.ok({ job_id: 't1' });
      await flush();
      ctl.destroy();
      expect(watches[0]!.stop).toHaveBeenCalled();
      watches[0]!.update(job({ status: 'done', meta: { page_count: 3, rendered: 3 } }));
      expect(store.get().preview).toEqual({ status: 'none' });
    });

    it('a run and a retry keep the preview (same file)', async () => {
      const { store, ctl, uploads, watches } = setup(removePagesTool);
      ctl.addFiles([pdf('a.pdf')]);
      uploads[0]!.ok({ job_id: 't1' });
      await flush();
      watches[0]!.update(job({ status: 'done', meta: { page_count: 4, rendered: 4 } }));
      ctl.setOption('pages', '2');
      ctl.start();
      uploads[1]!.fail(new ApiError(500, 'Boom.'));
      await flush();
      ctl.retry();
      expect(store.get().preview).toMatchObject({ status: 'ready', jobId: 't1' });
      expect(uploads.filter(u => u.toolId === 'thumbnails')).toHaveLength(1);
    });
  });

  it('destroy resets (clearing passwords) and silences callbacks', async () => {
    const { store, ctl, uploads, watches } = setup(protectTool);
    ctl.addFiles([pdf('a.pdf')]);
    ctl.setOption('password', 'pw');
    ctl.start();
    uploads[0]!.ok({ job_id: 'j1' });
    await flush();
    ctl.destroy();
    expect(store.get().options).toEqual({});
    expect(watches[0]!.stop).toHaveBeenCalled();
    watches[0]!.update(job({ status: 'done', download_url: '/x' }));
    watches[0]!.lost('gone');
    uploads[0]!.progress(90);
    expect(store.get()).toMatchObject({ phase: 'choosing', downloadUrl: null, error: null, progress: 0 });
  });
});
