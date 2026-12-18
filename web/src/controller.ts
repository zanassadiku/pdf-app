import { ApiError, MSG } from './api';
import { MIB, allFormatIds, sourceFormat } from './formats';
import type { Store } from './state';
import type { CreatedJob, FormatsResponse, JobStatus } from './types';

export interface Api {
  fetchFormats(): Promise<FormatsResponse>;
  uploadJob(file: File, target: string, options: Record<string, unknown>, onProgress: (percent: number) => void): Promise<CreatedJob>;
  watchJob(jobId: string, onUpdate: (job: JobStatus) => void, onLost: (message: string) => void): () => void;
}

const messageOf = (e: unknown) => (e instanceof ApiError ? e.message : MSG.generic);

function unsupportedMessage(data: FormatsResponse): string {
  const supported = allFormatIds(data).filter(id => (data.targets[id]?.length ?? 0) > 0).map(id => id.toUpperCase());
  return `We can't convert this file type yet. Supported: ${supported.join(', ')}.`;
}

export function createController(store: Store, api: Api) {
  let stopWatching: (() => void) | null = null;
  let gen = 0;
  const cancelWatch = () => {
    stopWatching?.();
    stopWatching = null;
  };

  async function load() {
    const p = store.get().phase;
    if (p !== 'loading' && p !== 'loadFailed') return;
    store.dispatch({ type: 'LOADING' });
    try {
      store.dispatch({ type: 'LOADED', data: await api.fetchFormats() });
    } catch (e) {
      store.dispatch({ type: 'LOAD_FAILED', message: messageOf(e) });
    }
  }

  function chooseFile(file: File) {
    const s = store.get();
    if (!s.data || s.phase === 'uploading' || s.phase === 'converting') return;
    const source = sourceFormat(file.name, s.data);
    if (!source) return store.dispatch({ type: 'REJECTED', message: unsupportedMessage(s.data) });
    if (file.size === 0) return store.dispatch({ type: 'REJECTED', message: 'That file is empty.' });
    const maxMb = s.data.max_mb[source];
    if (maxMb !== undefined && file.size > maxMb * MIB) {
      return store.dispatch({ type: 'REJECTED', message: `${source.toUpperCase()} files can be at most ${maxMb} MB.` });
    }
    gen++;
    cancelWatch();
    store.dispatch({ type: 'FILE_CHOSEN', file, source });
  }

  const chooseTarget = (target: string) => store.dispatch({ type: 'TARGET_CHOSEN', target });
  const setOption = (name: string, value: unknown) => store.dispatch({ type: 'OPTION_SET', name, value });

  function convert() {
    const s = store.get();
    if (s.phase !== 'ready' || !s.file || !s.target) return;
    const my = ++gen;
    const live = () => my === gen;
    store.dispatch({ type: 'UPLOAD_START' });
    api
      .uploadJob(s.file, s.target, s.options, percent => {
        if (live()) store.dispatch({ type: 'UPLOAD_PROGRESS', percent });
      })
      .then(job => {
        if (!live()) return;
        store.dispatch({ type: 'JOB_CREATED', jobId: job.job_id, warnings: job.warnings });
        stopWatching = api.watchJob(
          job.job_id,
          j => {
            if (live()) store.dispatch({ type: 'JOB_UPDATE', job: j });
          },
          message => {
            if (live()) store.dispatch({ type: 'FAILED', message });
          },
        );
        if (!live() || store.get().phase !== 'converting') cancelWatch();
      })
      .catch(e => {
        if (live()) store.dispatch({ type: 'FAILED', message: messageOf(e) });
      });
  }

  const isBusy = () => store.get().phase === 'uploading' || store.get().phase === 'converting';

  return {
    load,
    chooseFile,
    chooseTarget,
    setOption,
    convert,
    back() {
      if (isBusy()) return;
      gen++;
      cancelWatch();
      store.dispatch({ type: 'BACK' });
    },
    retry() {
      if (store.get().phase !== 'failed') return;
      gen++;
      cancelWatch();
      store.dispatch({ type: 'RETRY' });
    },
    reset() {
      gen++;
      cancelWatch();
      store.dispatch({ type: 'RESET' });
    },
  };
}
