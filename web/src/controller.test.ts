import { describe, expect, it, vi } from 'vitest';
import { ApiError, MSG } from './api';
import { createController } from './controller';
import type { Api } from './controller';
import { sample } from './fixtures';
import { createStore } from './state';
import type { JobStatus } from './types';

const ID = 'b'.repeat(32);
const done: JobStatus = {
  id: ID, status: 'done', progress: 100, source_format: 'png', target_format: 'jpg',
  warnings: [], error: '', download_url: `/api/jobs/${ID}/download`,
};

function setup(overrides: Partial<Api> = {}) {
  const store = createStore();
  const stop = vi.fn();
  const api: Api = {
    fetchFormats: vi.fn(async () => sample),
    uploadJob: vi.fn(async (_f, t, _o, onProgress) => {
      onProgress(50);
      return { job_id: ID, source_format: 'png', target_format: t, warnings: ['w'] };
    }),
    watchJob: vi.fn((_id, onUpdate) => { onUpdate(done); return stop; }),
    ...overrides,
  };
  return { store, api, stop, ctl: createController(store, api) };
}
const png = (size = 10, name = 'photo.png') => new File([new Uint8Array(size)], name);

describe('load', () => {
  it('loads formats into the store', async () => {
    const { ctl, store } = setup();
    await ctl.load();
    expect(store.get().phase).toBe('idle');
  });
  it('reports a friendly error and can retry', async () => {
    const fetchFormats = vi.fn().mockRejectedValueOnce(new ApiError(0, MSG.network)).mockResolvedValue(sample);
    const { ctl, store } = setup({ fetchFormats });
    await ctl.load();
    expect(store.get()).toMatchObject({ phase: 'loadFailed', error: MSG.network });
    await ctl.load();
    expect(store.get().phase).toBe('idle');
  });
});

describe('chooseFile', () => {
  it('accepts a supported file', async () => {
    const { ctl, store } = setup();
    await ctl.load();
    ctl.chooseFile(png());
    expect(store.get()).toMatchObject({ phase: 'chosen', source: 'png' });
  });
  it('rejects unsupported types and lists what is supported', async () => {
    const { ctl, store } = setup();
    await ctl.load();
    ctl.chooseFile(png(10, 'notes.xyz'));
    expect(store.get().phase).toBe('idle');
    expect(store.get().error).toMatch(/can't convert this file type/i);
    expect(store.get().error).toContain('PDF');
  });
  it('rejects empty files', async () => {
    const { ctl, store } = setup();
    await ctl.load();
    ctl.chooseFile(png(0));
    expect(store.get().error).toMatch(/empty/i);
  });
  it('rejects files over the per-format limit before uploading', async () => {
    const { ctl, store, api } = setup({ fetchFormats: vi.fn(async () => ({ ...sample, max_mb: { ...sample.max_mb, png: 1 } })) });
    await ctl.load();
    ctl.chooseFile(png(2 * 1024 * 1024));
    expect(store.get().error).toBe('PNG files can be at most 1 MB.');
    expect(api.uploadJob).not.toHaveBeenCalled();
  });
});

describe('convert', () => {
  it('uploads, watches the job and ends in done', async () => {
    const { ctl, store, api } = setup();
    await ctl.load();
    ctl.chooseFile(png());
    ctl.chooseTarget('jpg');
    ctl.setOption('quality', 80);
    ctl.convert();
    await vi.waitFor(() => expect(store.get().phase).toBe('done'));
    expect(api.uploadJob).toHaveBeenCalledWith(expect.any(File), 'jpg', { quality: 80 }, expect.any(Function));
    expect(store.get().downloadUrl).toBe(`/api/jobs/${ID}/download`);
  });
  it('maps upload errors to a failed state with the API sentence', async () => {
    const uploadJob = vi.fn().mockRejectedValue(new ApiError(503, 'The service is busy right now.'));
    const { ctl, store } = setup({ uploadJob });
    await ctl.load();
    ctl.chooseFile(png());
    ctl.chooseTarget('jpg');
    ctl.convert();
    await vi.waitFor(() => expect(store.get().phase).toBe('failed'));
    expect(store.get().error).toBe('The service is busy right now.');
  });
  it('maps unexpected errors to the generic sentence', async () => {
    const uploadJob = vi.fn().mockRejectedValue(new Error('boom: /srv/secret/path'));
    const { ctl, store } = setup({ uploadJob });
    await ctl.load();
    ctl.chooseFile(png());
    ctl.chooseTarget('jpg');
    ctl.convert();
    await vi.waitFor(() => expect(store.get().phase).toBe('failed'));
    expect(store.get().error).toBe(MSG.generic);
  });
  it('treats a lost job as a failure', async () => {
    const watchJob = vi.fn((_id: string, _u: unknown, onLost: (m: string) => void) => { onLost(MSG.gone); return () => {}; });
    const { ctl, store } = setup({ watchJob: watchJob as Api['watchJob'] });
    await ctl.load();
    ctl.chooseFile(png());
    ctl.chooseTarget('jpg');
    ctl.convert();
    await vi.waitFor(() => expect(store.get().phase).toBe('failed'));
    expect(store.get().error).toBe(MSG.gone);
  });
  it('reset stops watching the job', async () => {
    const watchJob = vi.fn(() => stop);
    const stop = vi.fn();
    const { ctl, store } = setup({ watchJob: watchJob as Api['watchJob'] });
    await ctl.load();
    ctl.chooseFile(png());
    ctl.chooseTarget('jpg');
    ctl.convert();
    await vi.waitFor(() => expect(store.get().phase).toBe('converting'));
    ctl.reset();
    expect(stop).toHaveBeenCalled();
    expect(store.get().phase).toBe('idle');
  });
  it('ignores convert() unless a target is chosen', async () => {
    const { ctl, api } = setup();
    await ctl.load();
    ctl.chooseFile(png());
    ctl.convert();
    expect(api.uploadJob).not.toHaveBeenCalled();
  });
});

describe('stale async work', () => {
  const deferred = <T,>() => {
    let resolve!: (v: T) => void;
    let reject!: (e: unknown) => void;
    const promise = new Promise<T>((a, b) => { resolve = a; reject = b; });
    return { promise, resolve, reject };
  };
  const created = { job_id: ID, source_format: 'png', target_format: 'jpg', warnings: [] };
  const flush = () => new Promise(r => setTimeout(r, 0));

  it('reset during upload: late resolve starts no watcher', async () => {
    const d = deferred<typeof created>();
    const { ctl, store, api } = setup({ uploadJob: vi.fn(() => d.promise) });
    await ctl.load();
    ctl.chooseFile(png());
    ctl.chooseTarget('jpg');
    ctl.convert();
    ctl.reset();
    d.resolve(created);
    await flush();
    expect(api.watchJob).not.toHaveBeenCalled();
    expect(store.get().phase).toBe('idle');
  });

  it('old upload settling does not affect a newer job', async () => {
    for (const settle of ['resolve', 'reject'] as const) {
      const d = deferred<typeof created>();
      const watchJob = vi.fn(() => () => {});
      const uploadJob = vi.fn()
        .mockImplementationOnce(() => d.promise)
        .mockImplementation(async () => ({ ...created, job_id: 'c'.repeat(32) }));
      const { ctl, store } = setup({ uploadJob, watchJob: watchJob as Api['watchJob'] });
      await ctl.load();
      ctl.chooseFile(png());
      ctl.chooseTarget('jpg');
      ctl.convert();
      ctl.reset();
      ctl.chooseFile(png());
      ctl.chooseTarget('jpg');
      ctl.convert();
      await vi.waitFor(() => expect(store.get().phase).toBe('converting'));
      if (settle === 'resolve') d.resolve(created); else d.reject(new ApiError(503, 'old'));
      await flush();
      expect(store.get()).toMatchObject({ phase: 'converting', jobId: 'c'.repeat(32) });
      expect(watchJob).toHaveBeenCalledTimes(1);
    }
  });

  it('ignores back() while uploading', async () => {
    const d = deferred<typeof created>();
    const { ctl, store } = setup({ uploadJob: vi.fn(() => d.promise) });
    await ctl.load();
    ctl.chooseFile(png());
    ctl.chooseTarget('jpg');
    ctl.convert();
    ctl.back();
    expect(store.get().phase).toBe('uploading');
  });

  it('double convert() starts one upload', async () => {
    const d = deferred<typeof created>();
    const { ctl, api } = setup({ uploadJob: vi.fn(() => d.promise) });
    await ctl.load();
    ctl.chooseFile(png());
    ctl.chooseTarget('jpg');
    ctl.convert();
    ctl.convert();
    expect(api.uploadJob).toHaveBeenCalledTimes(1);
  });

  it('back and retry stop the watcher', async () => {
    for (const act of ['back', 'retry'] as const) {
      const stop = vi.fn();
      let lost!: (m: string) => void;
      const watchJob = vi.fn((_i: string, _u: unknown, onLost: (m: string) => void) => { lost = onLost; return stop; });
      const { ctl, store } = setup({ watchJob: watchJob as Api['watchJob'] });
      await ctl.load();
      ctl.chooseFile(png());
      ctl.chooseTarget('jpg');
      ctl.convert();
      await vi.waitFor(() => expect(store.get().phase).toBe('converting'));
      lost('gone');
      expect(store.get().phase).toBe('failed');
      ctl[act]();
      expect(stop).toHaveBeenCalled();
    }
  });

  it('retry() outside the failed phase changes nothing', async () => {
    const stop = vi.fn();
    const watchJob = vi.fn(() => stop);
    const { ctl, store } = setup({ watchJob: watchJob as Api['watchJob'] });
    await ctl.load();
    ctl.chooseFile(png());
    ctl.chooseTarget('jpg');
    ctl.convert();
    expect(store.get().phase).toBe('uploading');
    ctl.retry();
    expect(store.get().phase).toBe('uploading');
    await vi.waitFor(() => expect(store.get().phase).toBe('converting'));
    ctl.retry();
    expect(store.get().phase).toBe('converting');
    expect(stop).not.toHaveBeenCalled();
  });
});
