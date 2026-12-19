import { ApiError, MSG } from './api';
import { pickerModeFor, pickerOptionNames } from './pagePicker';
import { addFiles, failed, hasValue, jobUpdate, moveFile, removeFile, reset, retry, setOption, setPreview, start, uploaded, uploadProgress } from './toolState';
import type { ToolStore } from './toolState';
import type { JobStatus } from './types';

export interface ToolApi {
  uploadTool(
    toolId: string, files: File[], options: Record<string, unknown>, onProgress: (pct: number) => void,
  ): { promise: Promise<{ job_id: string }>; abort: () => void };
  fetchJob(id: string): Promise<JobStatus>;
  watchJob(jobId: string, onUpdate: (job: JobStatus) => void, onLost: (message: string) => void): () => void;
}

export type ToolController = ReturnType<typeof createToolController>;

const messageOf = (e: unknown) => (e instanceof ApiError ? e.message : MSG.generic);

/** Option values worth sending: empty strings, null and NaN are left out so the server applies its defaults. */
function payload(options: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(options).filter(([, v]) => hasValue(v)));
}

/** The server renders at most this many thumbnails (and refuses page URLs above it). */
export const THUMB_MAX_PAGES = 200;

const count = (v: unknown) => (typeof v === 'number' && Number.isInteger(v) && v >= 0 ? v : null);

export function createToolController(store: ToolStore, api: ToolApi) {
  const mode = pickerModeFor(store.get().tool.id);
  const previews = mode !== null;
  /** Picker-written options describe one file's pages: back to the defaults when that file goes. */
  const resetPickerOptions = () => {
    if (!mode) return;
    for (const name of pickerOptionNames(mode)) {
      const o = store.get().tool.options.find(x => x.name === name);
      store.dispatch(setOption(name, o?.default ?? undefined));
    }
  };
  // Previews have their own generation token, so the run and the preview never cancel each other.
  let pgen = 0;
  let previewFile: File | null = null;
  let stopPreview: (() => void) | null = null;

  const cancelPreview = () => {
    pgen++;
    previewFile = null;
    stopPreview?.();
    stopPreview = null;
  };

  /** Keep the preview in step with the files: one PDF gets a background thumbnails job, anything else none. */
  function syncPreview() {
    if (!previews) return;
    const files = store.get().files;
    const file = files.length === 1 ? files[0]! : null;
    if (file === previewFile) return;
    if (previewFile) resetPickerOptions(); // the file they were picked on was swapped or removed
    cancelPreview();
    if (!file) {
      store.dispatch(setPreview({ status: 'none' }));
      return;
    }
    previewFile = file;
    const my = pgen;
    const live = () => my === pgen;
    const fail = () => {
      if (!live()) return;
      stopPreview?.();
      stopPreview = null;
      store.dispatch(setPreview({ status: 'failed' }));
    };
    store.dispatch(setPreview({ status: 'loading' }));
    // No options, ever: in particular never a password. An encrypted PDF simply fails to preview.
    const up = api.uploadTool('thumbnails', [file], {}, () => {});
    let stopWatch: (() => void) | null = null;
    stopPreview = () => { up.abort(); stopWatch?.(); };
    up.promise
      .then(({ job_id }) => {
        if (!live()) return;
        stopPreview = () => stopWatch?.();
        stopWatch = api.watchJob(
          job_id,
          j => {
            if (!live()) return;
            if (j.status === 'failed') return fail();
            if (j.status !== 'done') return;
            const pageCount = count(j.meta?.page_count);
            const rendered = count(j.meta?.rendered);
            if (!pageCount || rendered === null) return fail();
            stopPreview = null;
            store.dispatch(setPreview({ status: 'ready', jobId: job_id, pageCount, rendered: Math.min(rendered, pageCount, THUMB_MAX_PAGES) }));
          },
          fail,
        );
        if (!live()) stopWatch();
      })
      .catch(fail);
  }

  const withPreview = <A extends unknown[]>(fn: (...a: A) => void) => (...a: A) => {
    fn(...a);
    syncPreview();
  };

  // Generation token: every start/reset/retry bumps it, so callbacks from an older run do nothing.
  let gen = 0;
  let stopWatching: (() => void) | null = null;
  let abortUpload: (() => void) | null = null;

  const cancel = () => {
    gen++;
    abortUpload?.();
    abortUpload = null;
    stopWatching?.();
    stopWatching = null;
  };

  function start_() {
    const s = store.get();
    if (s.phase !== 'ready') return;
    const my = ++gen;
    const live = () => my === gen;
    store.dispatch(start());
    const up = api.uploadTool(s.tool.id, [...s.files], payload(s.options), pct => {
      if (live()) store.dispatch(uploadProgress(pct));
    });
    abortUpload = up.abort;
    up.promise
      .then(job => {
        if (!live()) return;
        abortUpload = null;
        store.dispatch(uploaded(job.job_id));
        stopWatching = api.watchJob(
          job.job_id,
          j => { if (live()) store.dispatch(jobUpdate(j)); },
          message => { if (live()) store.dispatch(failed(message)); },
        );
        if (!live() || store.get().phase !== 'converting') {
          stopWatching?.();
          stopWatching = null;
        }
      })
      .catch(e => {
        if (!live()) return;
        abortUpload = null;
        store.dispatch(failed(messageOf(e)));
      });
  }

  return {
    addFiles: withPreview((files: File[]) => {
      if (!files.length) return;
      const s = store.get();
      // A one-file tool swaps its file rather than refusing the new one.
      if (s.tool.max_files === 1 && s.files.length === 1 && (s.phase === 'choosing' || s.phase === 'ready')) {
        store.dispatch(removeFile(0));
      }
      store.dispatch(addFiles(files));
    }),
    removeFile: withPreview((index: number) => store.dispatch(removeFile(index))),
    moveFile: (from: number, to: number) => store.dispatch(moveFile(from, to)),
    setOption: (name: string, value: unknown) => store.dispatch(setOption(name, value)),
    start: start_,
    retry() {
      if (store.get().phase !== 'failed') return;
      cancel();
      store.dispatch(retry());
    },
    reset() {
      cancel();
      cancelPreview();
      store.dispatch(reset());
    },
    /** Leaving the page: stop everything and forget files and passwords. */
    destroy() {
      cancel();
      cancelPreview();
      store.dispatch(reset());
    },
  };
}
