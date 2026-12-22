import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, MAX_POLL_FAILURES, MSG, fetchFormats, messageFor, uploadJob, watchJob } from './api';
import type { JobStatus } from './types';

const ID = 'a'.repeat(32);
const job = (status: JobStatus['status'], extra: Partial<JobStatus> = {}): JobStatus => ({
  id: ID, status, progress: 0, source_format: 'csv', target_format: 'json', warnings: [], error: '', ...extra,
});
const jsonResponse = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

describe('messageFor', () => {
  it('uses the API detail when it is a string', () => {
    expect(messageFor(415, { detail: "We don't recognise this file type." })).toBe("We don't recognise this file type.");
  });
  it('maps a bare 429 to the rate-limit sentence', () => expect(messageFor(429, {})).toBe(MSG.rate));
  it("shows the server's 429 sentence (daily limit)", () => expect(messageFor(429, { detail: 'Log in to keep converting' })).toBe('Log in to keep converting'));
  it('never leaks non-string detail (e.g. validation arrays) or empty bodies', () => {
    expect(messageFor(422, { detail: [{ loc: ['body'], msg: 'bad' }] })).toBe(MSG.generic);
    expect(messageFor(502, null)).toBe(MSG.generic);
  });
  it('maps a bare 413 (from the proxy) to the too-large sentence', () => expect(messageFor(413, null)).toBe(MSG.tooLarge));
});

describe('fetchFormats', () => {
  it('returns the parsed body', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ formats: {} })));
    expect(await fetchFormats()).toEqual({ formats: {} });
  });
  it('turns a network failure into a friendly ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch'); }));
    await expect(fetchFormats()).rejects.toMatchObject({ status: 0, message: MSG.network });
  });
  it('turns an HTTP error into an ApiError with the API message', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'The service is busy right now.' }, 503)));
    const err = await fetchFormats().catch(e => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 503, message: 'The service is busy right now.' });
  });
});

class FakeXHR {
  static last: FakeXHR;
  upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  status = 0;
  responseText = '';
  method = ''; url = ''; body: FormData | null = null;
  constructor() { FakeXHR.last = this; }
  open(method: string, url: string) { this.method = method; this.url = url; }
  send(body: FormData) { this.body = body; }
}

describe('uploadJob', () => {
  beforeEach(() => vi.stubGlobal('XMLHttpRequest', FakeXHR));

  it('posts multipart file/target/options and reports progress', async () => {
    const progress: number[] = [];
    const file = new File(['a,b\n1,2\n'], 't.csv');
    const p = uploadJob(file, 'json', { quality: 80 }, n => progress.push(n));
    const x = FakeXHR.last;
    expect([x.method, x.url]).toEqual(['POST', '/api/jobs']);
    expect(x.body!.get('target')).toBe('json');
    expect(x.body!.get('options')).toBe('{"quality":80}');
    expect((x.body!.get('file') as File).name).toBe('t.csv');
    x.upload.onprogress!({ lengthComputable: true, loaded: 50, total: 200 });
    x.status = 202;
    x.responseText = JSON.stringify({ job_id: ID, source_format: 'csv', target_format: 'json', warnings: [] });
    x.onload!();
    expect(await p).toMatchObject({ job_id: ID });
    expect(progress).toEqual([25]);
  });

  it('rejects with the API message on HTTP errors', async () => {
    const p = uploadJob(new File(['x'], 'a.xyz'), 'json', {}, () => {});
    const x = FakeXHR.last;
    x.status = 415;
    x.responseText = JSON.stringify({ detail: "We don't recognise this file type." });
    x.onload!();
    await expect(p).rejects.toMatchObject({ status: 415, message: "We don't recognise this file type." });
  });

  it('rejects with the network message when the request fails', async () => {
    const p = uploadJob(new File(['x'], 'a.csv'), 'json', {}, () => {});
    FakeXHR.last.onerror!();
    await expect(p).rejects.toMatchObject({ status: 0, message: MSG.network });
  });
});

class FakeES {
  static last: FakeES;
  listeners: Record<string, Array<() => void>> = {};
  onmessage: ((e: { data: string }) => void) | null = null;
  closed = false;
  constructor(public url: string) { FakeES.last = this; }
  addEventListener(type: string, fn: () => void) { (this.listeners[type] ??= []).push(fn); }
  emit(type: string) { this.listeners[type]?.forEach(fn => fn()); }
  close() { this.closed = true; }
}

describe('watchJob', () => {
  beforeEach(() => vi.stubGlobal('EventSource', FakeES));

  it('streams updates and stops after a terminal status', () => {
    const seen: string[] = [];
    watchJob(ID, j => seen.push(j.status), () => {});
    const es = FakeES.last;
    expect(es.url).toBe(`/api/jobs/${ID}/events`);
    es.onmessage!({ data: JSON.stringify(job('processing', { progress: 40 })) });
    es.onmessage!({ data: JSON.stringify(job('done', { progress: 100 })) });
    expect(seen).toEqual(['processing', 'done']);
    expect(es.closed).toBe(true);
  });

  it('reports a job that is gone', () => {
    const lost = vi.fn();
    watchJob(ID, () => {}, lost);
    FakeES.last.emit('gone');
    expect(lost).toHaveBeenCalledWith(MSG.gone);
    expect(FakeES.last.closed).toBe(true);
  });

  it('falls back to polling on reconnect/error until the job finishes', async () => {
    vi.useFakeTimers();
    const replies = [job('processing', { progress: 10 }), job('done', { progress: 100 })];
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(replies.shift()!)));
    const seen: string[] = [];
    watchJob(ID, j => seen.push(j.status), () => {});
    FakeES.last.emit('reconnect');
    expect(FakeES.last.closed).toBe(true);
    await vi.advanceTimersByTimeAsync(10);
    await vi.advanceTimersByTimeAsync(1600);
    expect(seen).toEqual(['processing', 'done']);
    await vi.advanceTimersByTimeAsync(5000);
    expect(fetch).toHaveBeenCalledTimes(2); // stopped polling after done
  });

  it('reports lost when polling gets a 404', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ detail: 'Job not found or already expired.' }, 404)));
    const lost = vi.fn();
    watchJob(ID, () => {}, lost);
    FakeES.last.emit('error');
    await vi.advanceTimersByTimeAsync(10);
    expect(lost).toHaveBeenCalledWith(MSG.gone);
  });

  it('stop() closes the stream and silences further updates', () => {
    const onUpdate = vi.fn();
    const stop = watchJob(ID, onUpdate, () => {});
    stop();
    expect(FakeES.last.closed).toBe(true);
    FakeES.last.onmessage!({ data: JSON.stringify(job('processing')) });
    expect(onUpdate).not.toHaveBeenCalled();
  });

  it('polls straight away when EventSource is unavailable', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('EventSource', undefined);
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(job('done', { progress: 100 }))));
    const seen: string[] = [];
    watchJob(ID, j => seen.push(j.status), () => {});
    await vi.advanceTimersByTimeAsync(10);
    expect(seen).toEqual(['done']);
  });
});

describe('watchJob poll failures', () => {
  beforeEach(() => vi.stubGlobal('EventSource', FakeES));

  it.each([[0], [502]])('gives up with the network message after repeated failures (status %i)', async status => {
    vi.useFakeTimers();
    const fetchMock = vi.fn(async () => {
      if (status === 0) throw new TypeError('Failed to fetch');
      return jsonResponse({}, status);
    });
    vi.stubGlobal('fetch', fetchMock);
    const lost = vi.fn();
    watchJob(ID, () => {}, lost);
    FakeES.last.emit('error');
    await vi.advanceTimersByTimeAsync(1500 * (MAX_POLL_FAILURES + 2));
    expect(lost).toHaveBeenCalledTimes(1);
    expect(lost).toHaveBeenCalledWith(MSG.network);
    expect(fetchMock).toHaveBeenCalledTimes(MAX_POLL_FAILURES);
    await vi.advanceTimersByTimeAsync(10000);
    expect(fetchMock).toHaveBeenCalledTimes(MAX_POLL_FAILURES);
  });

  it('a successful poll resets the failure counter', async () => {
    vi.useFakeTimers();
    let n = 0;
    const fetchMock = vi.fn(async () => {
      n++;
      if (n === MAX_POLL_FAILURES) return jsonResponse(job('processing'));
      if (n > MAX_POLL_FAILURES * 2 - 2) return jsonResponse(job('done'));
      throw new TypeError('Failed to fetch');
    });
    vi.stubGlobal('fetch', fetchMock);
    const lost = vi.fn();
    const seen: string[] = [];
    watchJob(ID, j => seen.push(j.status), lost);
    FakeES.last.emit('error');
    await vi.advanceTimersByTimeAsync(1500 * MAX_POLL_FAILURES * 2 + 100);
    expect(lost).not.toHaveBeenCalled();
    expect(seen).toEqual(['processing', 'done']);
  });

  it('falls back to polling on a malformed SSE frame', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(job('done'))));
    const seen: string[] = [];
    watchJob(ID, j => seen.push(j.status), () => {});
    expect(() => FakeES.last.onmessage!({ data: '{not json' })).not.toThrow();
    expect(FakeES.last.closed).toBe(true);
    await vi.advanceTimersByTimeAsync(10);
    expect(seen).toEqual(['done']);
  });
});
