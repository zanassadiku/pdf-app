import { ApiError, MSG } from './api';
import { addFiles, failed, hasValue, jobUpdate, moveFile, removeFile, reset, retry, setOption, start, uploaded, uploadProgress } from './toolState';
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

export function createToolController(store: ToolStore, api: ToolApi) {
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
    addFiles(files: File[]) {
      if (!files.length) return;
      const s = store.get();
      // A one-file tool swaps its file rather than refusing the new one.
      if (s.tool.max_files === 1 && s.files.length === 1 && (s.phase === 'choosing' || s.phase === 'ready')) {
        store.dispatch(removeFile(0));
      }
      store.dispatch(addFiles(files));
    },
    removeFile: (index: number) => store.dispatch(removeFile(index)),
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
      store.dispatch(reset());
    },
    /** Leaving the page: stop everything and forget files and passwords. */
    destroy() {
      cancel();
      store.dispatch(reset());
    },
  };
}
