import { describe, expect, it } from 'vitest';
import { compressTool, mergeTool, opt, pdf, protectTool, splitTool } from './toolFixtures';
import {
  addFiles, failed, initialToolState, jobUpdate, moveFile, reduce, removeFile, reset, retry, setOption, start, uploaded, uploadProgress,
} from './toolState';
import type { ToolState } from './toolState';
import type { JobStatus } from './types';

const run = (s: ToolState, ...actions: Parameters<typeof reduce>[1][]) => actions.reduce(reduce, s);
const job = (p: Partial<JobStatus>): JobStatus => ({
  id: 'j1', status: 'processing', progress: 0, source_format: 'pdf', target_format: 'pdf', warnings: [], error: '', ...p,
});

describe('initialToolState', () => {
  it('starts choosing, with option defaults from the tool', () => {
    const s = initialToolState(splitTool);
    expect(s.phase).toBe('choosing');
    expect(s.tool).toBe(splitTool);
    expect(s.options).toEqual({ mode: 'ranges', ranges: '', every: 1 });
    expect(s).toMatchObject({ files: [], progress: 0, error: null, jobId: null, downloadUrl: null, warnings: [], meta: {}, fileNote: null });
  });
  it('omits null defaults', () => {
    expect(initialToolState(protectTool).options).toEqual({});
  });
});

describe('addFiles', () => {
  it('appends in order and becomes ready at min_files', () => {
    const a = pdf('a.pdf'), b = pdf('b.pdf');
    const s1 = reduce(initialToolState(mergeTool), addFiles([a]));
    expect(s1.phase).toBe('choosing');
    const s2 = reduce(s1, addFiles([b]));
    expect(s2.files).toEqual([a, b]);
    expect(s2.phase).toBe('ready');
  });
  it('ignores duplicates by name, size and lastModified', () => {
    const a = pdf('a.pdf', 10, 5);
    const twin = pdf('a.pdf', 10, 5);
    const other = pdf('a.pdf', 10, 6);
    const s = run(initialToolState(mergeTool), addFiles([a]), addFiles([twin, other]));
    expect(s.files).toEqual([a, other]);
  });
  it('never exceeds max_files and says so', () => {
    const files = ['1', '2', '3', '4', '5'].map(n => pdf(`${n}.pdf`));
    const s = reduce(initialToolState(mergeTool), addFiles(files));
    expect(s.files).toEqual(files.slice(0, 3));
    expect(s.fileNote).toBe('Only 3 files allowed — extra files were ignored.');
    const s2 = reduce(s, removeFile(0));
    expect(s2.fileNote).toBeNull();
  });
  it('uses the singular for a one-file tool', () => {
    const s = reduce(initialToolState(compressTool), addFiles([pdf('a.pdf'), pdf('b.pdf')]));
    expect(s.files).toHaveLength(1);
    expect(s.fileNote).toBe('Only 1 file allowed — extra files were ignored.');
  });
  it('is ignored while busy or done', () => {
    const s = run(initialToolState(compressTool), addFiles([pdf('a.pdf')]), start());
    expect(reduce(s, addFiles([pdf('b.pdf')]))).toBe(s);
  });
});

describe('ready conditions', () => {
  it('a required password must be non-empty', () => {
    const s = reduce(initialToolState(protectTool), addFiles([pdf('a.pdf')]));
    expect(s.phase).toBe('choosing');
    const s2 = reduce(s, setOption('password', 'hunter2'));
    expect(s2.phase).toBe('ready');
    expect(reduce(s2, setOption('password', '')).phase).toBe('choosing');
    expect(reduce(s2, setOption('password', undefined)).phase).toBe('choosing');
  });
  it('a required number must be a real number', () => {
    const tool = { ...compressTool, options: [opt({ name: 'n', kind: 'int', required: true })] };
    const s = reduce(initialToolState(tool), addFiles([pdf('a.pdf')]));
    expect(reduce(s, setOption('n', Number.NaN)).phase).toBe('choosing');
    expect(reduce(s, setOption('n', 0)).phase).toBe('ready');
  });
  it('removing below min_files goes back to choosing', () => {
    const s = run(initialToolState(mergeTool), addFiles([pdf('a.pdf'), pdf('b.pdf')]), removeFile(1));
    expect(s.phase).toBe('choosing');
    expect(s.files.map(f => f.name)).toEqual(['a.pdf']);
  });
});

describe('moveFile', () => {
  it('reorders only when the tool is ordered', () => {
    const [a, b, c] = [pdf('a.pdf'), pdf('b.pdf'), pdf('c.pdf')];
    const s = run(initialToolState(mergeTool), addFiles([a!, b!, c!]), moveFile(2, 0));
    expect(s.files).toEqual([c, a, b]);
    const unordered = { ...mergeTool, ordered: false };
    const u = reduce(initialToolState(unordered), addFiles([a!, b!]));
    expect(reduce(u, moveFile(1, 0))).toBe(u);
  });
  it('ignores out-of-range indexes', () => {
    const s = reduce(initialToolState(mergeTool), addFiles([pdf('a.pdf'), pdf('b.pdf')]));
    expect(reduce(s, moveFile(0, 5))).toBe(s);
    expect(reduce(s, moveFile(-1, 0))).toBe(s);
  });
});

describe('run flow', () => {
  const ready = () => run(initialToolState(compressTool), addFiles([pdf('a.pdf', 4000)]));
  it('uploads, converts and finishes with the download, meta and warnings', () => {
    let s = run(ready(), start(), uploadProgress(40));
    expect(s).toMatchObject({ phase: 'uploading', progress: 40 });
    s = run(s, uploaded('j1'));
    expect(s).toMatchObject({ phase: 'converting', jobId: 'j1', progress: 0 });
    s = run(s, jobUpdate(job({ progress: 30 })), jobUpdate(job({ progress: 20 })));
    expect(s.progress).toBe(30);
    s = reduce(s, jobUpdate(job({ status: 'done', progress: 100, download_url: '/api/jobs/j1/download', warnings: ['w'], meta: { before: 4000, after: 1000 } })));
    expect(s).toMatchObject({ phase: 'done', downloadUrl: '/api/jobs/j1/download', warnings: ['w'], meta: { before: 4000, after: 1000 }, output: 'pdf' });
  });
  it('a failed job shows its error; failed() only while busy', () => {
    const s = run(ready(), start(), uploaded('j1'), jobUpdate(job({ status: 'failed', error: 'Bad PDF.' })));
    expect(s).toMatchObject({ phase: 'failed', error: 'Bad PDF.' });
    expect(reduce(ready(), failed('x')).phase).toBe('ready');
    expect(run(ready(), start(), failed('Network.')).error).toBe('Network.');
  });
  it('start only from ready', () => {
    const s = initialToolState(compressTool);
    expect(reduce(s, start())).toBe(s);
  });
  it('retry goes back to ready keeping files and options', () => {
    const s = run(initialToolState(protectTool), addFiles([pdf('a.pdf')]), setOption('password', 'pw'), start(), failed('Nope.'), retry());
    expect(s).toMatchObject({ phase: 'ready', error: null, options: { password: 'pw' } });
    expect(s.files).toHaveLength(1);
  });
  it('done clears the options (passwords are not kept)', () => {
    const s = run(initialToolState(protectTool), addFiles([pdf('a.pdf')]), setOption('password', 'pw'), start(), uploaded('j'),
      jobUpdate(job({ status: 'done', download_url: '/d' })));
    expect(s.options).toEqual({});
  });
  it('reset returns to choosing with nothing kept', () => {
    const s = run(initialToolState(protectTool), addFiles([pdf('a.pdf')]), setOption('password', 'pw'), reset());
    expect(s).toEqual(initialToolState(protectTool));
  });
});
