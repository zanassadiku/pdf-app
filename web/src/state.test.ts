import { describe, expect, it } from 'vitest';
import { sample } from './fixtures';
import { createStore, initialState, reduce } from './state';
import type { Action, State } from './state';
import type { JobStatus } from './types';

const run = (actions: Action[], from: State = initialState()) => actions.reduce(reduce, from);
const file = new File(['x'], 'photo.png');
const loaded: Action = { type: 'LOADED', data: sample };
const job = (status: JobStatus['status'], extra: Partial<JobStatus> = {}): JobStatus => ({
  id: 'a'.repeat(32), status, progress: 0, source_format: 'png', target_format: 'jpg', warnings: [], error: '', ...extra,
});
const ready: Action[] = [loaded, { type: 'FILE_CHOSEN', file, source: 'png' }, { type: 'TARGET_CHOSEN', target: 'jpg' }];

describe('reduce', () => {
  it('starts loading, then idle once formats arrive', () => {
    expect(initialState().phase).toBe('loading');
    expect(run([loaded]).phase).toBe('idle');
    expect(run([{ type: 'LOAD_FAILED', message: 'nope' }]).phase).toBe('loadFailed');
    expect(run([{ type: 'LOAD_FAILED', message: 'nope' }, { type: 'LOADING' }]).phase).toBe('loading');
  });

  it('ignores files before formats are loaded', () => {
    expect(run([{ type: 'FILE_CHOSEN', file, source: 'png' }]).phase).toBe('loading');
  });

  it('chooses a file, then a target, taking warnings from the loaded formats', () => {
    const s = run(ready);
    expect(s).toMatchObject({ phase: 'ready', source: 'png', target: 'jpg', warnings: ['JPG is lossy and cannot store transparency.'] });
  });

  it('changing the target clears options and swaps warnings', () => {
    const s = run([...ready, { type: 'OPTION_SET', name: 'quality', value: 80 }, { type: 'TARGET_CHOSEN', target: 'pdf' }]);
    expect(s.options).toEqual({});
    expect(s.warnings).toEqual([]);
  });

  it('sets and removes options', () => {
    const s = run([...ready, { type: 'OPTION_SET', name: 'quality', value: 80 }]);
    expect(s.options).toEqual({ quality: 80 });
    expect(reduce(s, { type: 'OPTION_SET', name: 'quality', value: undefined }).options).toEqual({});
  });

  it('runs the happy path to done', () => {
    const s = run([
      ...ready,
      { type: 'UPLOAD_START' },
      { type: 'UPLOAD_PROGRESS', percent: 60 },
      { type: 'JOB_CREATED', jobId: 'j', warnings: ['w'] },
      { type: 'JOB_UPDATE', job: job('processing', { progress: 40 }) },
      { type: 'JOB_UPDATE', job: job('processing', { progress: 20 }) },
    ]);
    expect(s).toMatchObject({ phase: 'converting', jobId: 'j', progress: 40, warnings: ['w'] });
    const done = reduce(s, { type: 'JOB_UPDATE', job: job('done', { progress: 100, download_url: '/api/jobs/j/download' }) });
    expect(done).toMatchObject({ phase: 'done', downloadUrl: '/api/jobs/j/download', progress: 100 });
  });

  it('shows the API error on a failed job and a generic one when empty', () => {
    const base = run([...ready, { type: 'UPLOAD_START' }, { type: 'JOB_CREATED', jobId: 'j', warnings: [] }]);
    expect(reduce(base, { type: 'JOB_UPDATE', job: job('failed', { error: 'Could not convert.' }) }).error).toBe('Could not convert.');
    expect(reduce(base, { type: 'JOB_UPDATE', job: job('failed') }).error).toMatch(/failed/i);
  });

  it('FAILED only applies while uploading or converting', () => {
    expect(run([loaded, { type: 'FAILED', message: 'x' }]).phase).toBe('idle');
    expect(run([...ready, { type: 'UPLOAD_START' }, { type: 'FAILED', message: 'x' }])).toMatchObject({ phase: 'failed', error: 'x' });
  });

  it('retry keeps file and target; back keeps only the file', () => {
    const failed = run([...ready, { type: 'UPLOAD_START' }, { type: 'FAILED', message: 'x' }]);
    expect(reduce(failed, { type: 'RETRY' })).toMatchObject({ phase: 'ready', target: 'jpg', error: undefined });
    expect(reduce(failed, { type: 'BACK' })).toMatchObject({ phase: 'chosen', target: undefined, source: 'png' });
  });

  it('does not accept a new file while busy, but does after reset', () => {
    const busy = run([...ready, { type: 'UPLOAD_START' }]);
    expect(reduce(busy, { type: 'FILE_CHOSEN', file: new File(['y'], 'b.png'), source: 'png' }).file).toBe(file);
    expect(reduce(busy, { type: 'REJECTED', message: 'x' }).phase).toBe('uploading');
    expect(reduce(busy, { type: 'RESET' })).toMatchObject({ phase: 'idle', file: undefined });
  });

  it('ignores BACK while uploading or converting', () => {
    const up = run([...ready, { type: 'UPLOAD_START' }]);
    expect(reduce(up, { type: 'BACK' })).toBe(up);
    const conv = reduce(up, { type: 'JOB_CREATED', jobId: 'j', warnings: [] });
    expect(reduce(conv, { type: 'BACK' })).toBe(conv);
  });

  it('a rejected file returns to idle with the message', () => {
    expect(run([loaded, { type: 'REJECTED', message: 'Unsupported.' }])).toMatchObject({ phase: 'idle', error: 'Unsupported.' });
  });
});

describe('createStore', () => {
  it('notifies subscribers with new and previous state', () => {
    const store = createStore();
    const seen: string[] = [];
    store.subscribe((s, prev) => seen.push(`${prev.phase}>${s.phase}`));
    store.dispatch(loaded);
    expect(seen).toEqual(['loading>idle']);
    expect(store.get().phase).toBe('idle');
  });
});
