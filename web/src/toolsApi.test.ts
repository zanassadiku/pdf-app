import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, MSG } from './api';
import { fetchTools, uploadTool } from './toolsApi';
import type { ToolsCatalog } from './tools-types';

const catalog: ToolsCatalog = {
  groups: [{ id: 'organize', title: 'Organize' }],
  tools: [{ id: 'merge', group: 'organize', title: 'Merge PDF', blurb: 'b', accepts: ['pdf'], min_files: 2, max_files: 20, ordered: true, note: '', options: [] }],
  max_mb: 50,
};
afterEach(() => vi.unstubAllGlobals());

describe('fetchTools', () => {
  it('parses the catalog', async () => {
    const f = vi.fn(async () => new Response(JSON.stringify(catalog), { status: 200 }));
    vi.stubGlobal('fetch', f);
    expect(await fetchTools()).toEqual(catalog);
    expect(f).toHaveBeenCalledWith('/api/tools');
  });
  it('throws ApiError on non-200', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ detail: 'busy' }), { status: 503 })));
    const err = await fetchTools().catch(e => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 503, message: 'busy' });
  });
});

class FakeXHR {
  static last: FakeXHR;
  upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  status = 0; responseText = ''; method = ''; url = ''; aborted = false; body: FormData | null = null;
  constructor() { FakeXHR.last = this; }
  open(m: string, u: string) { this.method = m; this.url = u; }
  send(b: FormData) { this.body = b; }
  abort() { this.aborted = true; }
}

describe('uploadTool', () => {
  beforeEach(() => vi.stubGlobal('XMLHttpRequest', FakeXHR));

  it('posts files in order plus options, reports progress, resolves job_id on 202', async () => {
    const progress: number[] = [];
    const files = [new File(['1'], 'a.pdf'), new File(['2'], 'b.pdf'), new File(['3'], 'c.pdf')];
    const { promise } = uploadTool('merge', files, { x: 1 }, n => progress.push(n));
    const x = FakeXHR.last;
    expect([x.method, x.url]).toEqual(['POST', '/api/tools/merge']);
    expect((x.body!.getAll('files') as File[]).map(f => f.name)).toEqual(['a.pdf', 'b.pdf', 'c.pdf']);
    expect(x.body!.get('options')).toBe('{"x":1}');
    x.upload.onprogress!({ lengthComputable: true, loaded: 1, total: 4 });
    x.status = 202;
    x.responseText = JSON.stringify({ job_id: 'abc' });
    x.onload!();
    expect(await promise).toEqual({ job_id: 'abc' });
    expect(progress).toEqual([25]);
  });
  it('rejects with the server detail on 4xx', async () => {
    const { promise } = uploadTool('merge', [new File(['x'], 'a.pdf')], {}, () => {});
    const x = FakeXHR.last;
    x.status = 422; x.responseText = JSON.stringify({ detail: 'Need two files.' });
    x.onload!();
    await expect(promise).rejects.toMatchObject({ status: 422, message: 'Need two files.' });
  });
  it('rejects with the network message on error', async () => {
    const { promise } = uploadTool('merge', [new File(['x'], 'a.pdf')], {}, () => {});
    FakeXHR.last.onerror!();
    await expect(promise).rejects.toMatchObject({ status: 0, message: MSG.network });
  });
  it('abort() aborts the request and rejects', async () => {
    const { promise, abort } = uploadTool('merge', [new File(['x'], 'a.pdf')], {}, () => {});
    abort();
    expect(FakeXHR.last.aborted).toBe(true);
    FakeXHR.last.onabort?.();
    await expect(promise).rejects.toBeInstanceOf(ApiError);
  });
});
