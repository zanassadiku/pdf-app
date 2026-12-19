import { describe, expect, it, vi } from 'vitest';
import { ApiError } from './api';
import { createToolController } from './toolController';
import type { ToolApi } from './toolController';
import { compressTool, mergeTool, pdf, protectTool } from './toolFixtures';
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
