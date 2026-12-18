import type { FormatsResponse, JobStatus } from './types';

export type Phase =
  | 'loading' | 'loadFailed' | 'idle' | 'chosen' | 'ready' | 'uploading' | 'converting' | 'done' | 'failed';

export interface State {
  phase: Phase;
  data?: FormatsResponse;
  file?: File;
  source?: string;
  target?: string;
  warnings: string[];
  options: Record<string, unknown>;
  percent: number;
  progress: number;
  jobId?: string;
  downloadUrl?: string;
  error?: string;
}

export type Action =
  | { type: 'LOADING' }
  | { type: 'LOADED'; data: FormatsResponse }
  | { type: 'LOAD_FAILED'; message: string }
  | { type: 'REJECTED'; message: string }
  | { type: 'FILE_CHOSEN'; file: File; source: string }
  | { type: 'TARGET_CHOSEN'; target: string }
  | { type: 'OPTION_SET'; name: string; value: unknown }
  | { type: 'UPLOAD_START' }
  | { type: 'UPLOAD_PROGRESS'; percent: number }
  | { type: 'JOB_CREATED'; jobId: string; warnings: string[] }
  | { type: 'JOB_UPDATE'; job: JobStatus }
  | { type: 'FAILED'; message: string }
  | { type: 'BACK' }
  | { type: 'RETRY' }
  | { type: 'RESET' };

export const GENERIC_FAILURE = 'The conversion failed. Please try another format.';

export const initialState = (): State => ({ phase: 'loading', warnings: [], options: {}, percent: 0, progress: 0 });

const busy = (s: State) => s.phase === 'uploading' || s.phase === 'converting';

const cleared = (s: State): State => ({
  ...s, file: undefined, source: undefined, target: undefined, warnings: [], options: {},
  percent: 0, progress: 0, jobId: undefined, downloadUrl: undefined, error: undefined,
});

export function reduce(s: State, a: Action): State {
  switch (a.type) {
    case 'LOADING':
      return { ...s, phase: 'loading', error: undefined };
    case 'LOADED':
      return { ...s, phase: 'idle', data: a.data, error: undefined };
    case 'LOAD_FAILED':
      return { ...s, phase: 'loadFailed', error: a.message };
    case 'REJECTED':
      return !s.data || busy(s) ? s : { ...cleared(s), phase: 'idle', error: a.message };
    case 'FILE_CHOSEN':
      return !s.data || busy(s) ? s : { ...cleared(s), phase: 'chosen', file: a.file, source: a.source };
    case 'TARGET_CHOSEN':
      if (s.phase !== 'chosen' && s.phase !== 'ready' && s.phase !== 'failed') return s;
      return {
        ...s, phase: 'ready', target: a.target, options: {}, error: undefined,
        warnings: s.data?.warnings[s.source ?? '']?.[a.target] ?? [],
      };
    case 'OPTION_SET': {
      if (s.phase !== 'ready') return s;
      const options = { ...s.options };
      if (a.value === undefined) delete options[a.name];
      else options[a.name] = a.value;
      return { ...s, options };
    }
    case 'UPLOAD_START':
      return s.phase === 'ready' ? { ...s, phase: 'uploading', percent: 0, progress: 0, error: undefined } : s;
    case 'UPLOAD_PROGRESS':
      return s.phase === 'uploading' ? { ...s, percent: a.percent } : s;
    case 'JOB_CREATED':
      return s.phase === 'uploading' ? { ...s, phase: 'converting', jobId: a.jobId, warnings: a.warnings, percent: 100 } : s;
    case 'JOB_UPDATE':
      if (s.phase !== 'converting') return s;
      if (a.job.status === 'done') {
        return { ...s, phase: 'done', progress: 100, downloadUrl: a.job.download_url, warnings: a.job.warnings };
      }
      if (a.job.status === 'failed') return { ...s, phase: 'failed', error: a.job.error || GENERIC_FAILURE };
      return { ...s, progress: Math.max(s.progress, a.job.progress) };
    case 'FAILED':
      return busy(s) ? { ...s, phase: 'failed', error: a.message } : s;
    case 'BACK':
      return s.file && (s.phase === 'ready' || s.phase === 'failed' || s.phase === 'done')
        ? { ...s, phase: 'chosen', target: undefined, warnings: [], options: {}, error: undefined,
            percent: 0, progress: 0, jobId: undefined, downloadUrl: undefined }
        : s;
    case 'RETRY':
      if (s.phase !== 'failed' || !s.file) return s;
      if (!s.target) return reduce(s, { type: 'BACK' });
      return { ...s, phase: 'ready', error: undefined, percent: 0, progress: 0, jobId: undefined };
    case 'RESET':
      return { ...cleared(s), phase: s.data ? 'idle' : s.phase };
  }
}

export interface Store {
  get(): State;
  dispatch(a: Action): void;
  subscribe(fn: (s: State, prev: State) => void): void;
}

export function createStore(): Store {
  let state = initialState();
  const subscribers: Array<(s: State, prev: State) => void> = [];
  return {
    get: () => state,
    dispatch(a) {
      const prev = state;
      state = reduce(state, a);
      if (state !== prev) subscribers.forEach(fn => fn(state, prev));
    },
    subscribe: fn => { subscribers.push(fn); },
  };
}
