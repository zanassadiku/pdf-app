import { GENERIC_FAILURE } from './state';
import type { ToolInfo } from './tools-types';
import type { JobStatus } from './types';

export type ToolPhase = 'choosing' | 'ready' | 'uploading' | 'converting' | 'done' | 'failed';

/** Page previews for the page tools: a background `thumbnails` job for the one chosen PDF. */
export type PreviewState =
  | { status: 'none' }
  | { status: 'loading' }
  | { status: 'ready'; jobId: string; pageCount: number; rendered: number }
  | { status: 'failed' };

export interface ToolState {
  phase: ToolPhase;
  tool: ToolInfo;
  files: File[];
  /** Option values, passwords included: in memory only, never persisted, cleared on done and reset. */
  options: Record<string, unknown>;
  /** Upload percent while uploading, job progress while converting. */
  progress: number;
  error: string | null;
  jobId: string | null;
  downloadUrl: string | null;
  warnings: string[];
  meta: Record<string, unknown>;
  fileNote: string | null;
  /** Output format reported by the job (e.g. "pdf", "zip"), once known. */
  output: string | null;
  preview: PreviewState;
}

export type ToolAction =
  | { type: 'addFiles'; files: File[] }
  | { type: 'removeFile'; index: number }
  | { type: 'moveFile'; from: number; to: number }
  | { type: 'setOption'; name: string; value: unknown }
  | { type: 'start' }
  | { type: 'uploadProgress'; pct: number }
  | { type: 'uploaded'; jobId: string }
  | { type: 'jobUpdate'; job: JobStatus }
  | { type: 'failed'; message: string }
  | { type: 'retry' }
  | { type: 'reset' }
  | { type: 'preview'; preview: PreviewState };

export const addFiles = (files: File[]): ToolAction => ({ type: 'addFiles', files });
export const removeFile = (index: number): ToolAction => ({ type: 'removeFile', index });
export const moveFile = (from: number, to: number): ToolAction => ({ type: 'moveFile', from, to });
export const setOption = (name: string, value: unknown): ToolAction => ({ type: 'setOption', name, value });
export const start = (): ToolAction => ({ type: 'start' });
export const uploadProgress = (pct: number): ToolAction => ({ type: 'uploadProgress', pct });
export const uploaded = (jobId: string): ToolAction => ({ type: 'uploaded', jobId });
export const jobUpdate = (job: JobStatus): ToolAction => ({ type: 'jobUpdate', job });
export const failed = (message: string): ToolAction => ({ type: 'failed', message });
export const retry = (): ToolAction => ({ type: 'retry' });
export const reset = (): ToolAction => ({ type: 'reset' });
export const setPreview = (preview: PreviewState): ToolAction => ({ type: 'preview', preview });

export function defaultOptions(tool: ToolInfo): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const o of tool.options) if (o.default !== null && o.default !== undefined) out[o.name] = o.default;
  return out;
}

export const initialToolState = (tool: ToolInfo): ToolState => ({
  phase: 'choosing', tool, files: [], options: defaultOptions(tool), progress: 0, error: null,
  jobId: null, downloadUrl: null, warnings: [], meta: {}, fileNote: null, output: null,
  preview: { status: 'none' },
});

/** True when a value counts as "filled in" for a required option. */
export const hasValue = (v: unknown) =>
  v !== undefined && v !== null && !(typeof v === 'string' && v.trim() === '') && !(typeof v === 'number' && Number.isNaN(v));

export const isReady = (s: Pick<ToolState, 'tool' | 'files' | 'options'>) =>
  s.files.length >= s.tool.min_files && s.tool.options.every(o => !o.required || hasValue(s.options[o.name]));

const editable = (s: ToolState) => s.phase === 'choosing' || s.phase === 'ready';
const busy = (s: ToolState) => s.phase === 'uploading' || s.phase === 'converting';
const settle = (s: ToolState): ToolState => ({ ...s, phase: isReady(s) ? 'ready' : 'choosing' });
const key = (f: File) => `${f.name}\u0000${f.size}\u0000${f.lastModified}`;

export function reduce(s: ToolState, a: ToolAction): ToolState {
  switch (a.type) {
    case 'addFiles': {
      if (!editable(s)) return s;
      const seen = new Set(s.files.map(key));
      const files = [...s.files];
      let dropped = false;
      for (const f of a.files) {
        if (seen.has(key(f))) continue;
        if (files.length >= s.tool.max_files) { dropped = true; continue; }
        seen.add(key(f));
        files.push(f);
      }
      const max = s.tool.max_files;
      const fileNote = dropped ? `Only ${max} ${max === 1 ? 'file' : 'files'} allowed — extra files were ignored.` : null;
      return settle({ ...s, files, fileNote });
    }
    case 'removeFile':
      if (!editable(s) || a.index < 0 || a.index >= s.files.length) return s;
      return settle({ ...s, files: s.files.filter((_, i) => i !== a.index), fileNote: null });
    case 'moveFile': {
      const n = s.files.length;
      if (!editable(s) || !s.tool.ordered || a.from === a.to || a.from < 0 || a.to < 0 || a.from >= n || a.to >= n) return s;
      const files = [...s.files];
      const [f] = files.splice(a.from, 1);
      files.splice(a.to, 0, f!);
      return { ...s, files };
    }
    case 'setOption': {
      if (!editable(s)) return s;
      const options = { ...s.options };
      if (a.value === undefined) delete options[a.name];
      else options[a.name] = a.value;
      return settle({ ...s, options });
    }
    case 'start':
      return s.phase === 'ready'
        ? { ...s, phase: 'uploading', progress: 0, error: null, fileNote: null, jobId: null, downloadUrl: null, warnings: [], meta: {}, output: null }
        : s;
    case 'uploadProgress':
      return s.phase === 'uploading' ? { ...s, progress: Math.max(0, Math.min(100, a.pct)) } : s;
    case 'uploaded':
      return s.phase === 'uploading' ? { ...s, phase: 'converting', jobId: a.jobId, progress: 0 } : s;
    case 'jobUpdate': {
      if (s.phase !== 'converting') return s;
      const j = a.job;
      const output = j.target_format || s.output;
      if (j.status === 'done') {
        return {
          ...s, phase: 'done', progress: 100, downloadUrl: j.download_url ?? null, warnings: j.warnings ?? [],
          meta: j.meta ?? {}, output, options: defaultOptions(s.tool),
        };
      }
      if (j.status === 'failed') return { ...s, phase: 'failed', error: j.error || GENERIC_FAILURE, output };
      const progress = Math.max(s.progress, j.progress);
      return progress === s.progress && output === s.output ? s : { ...s, progress, output };
    }
    case 'failed':
      return busy(s) ? { ...s, phase: 'failed', error: a.message } : s;
    case 'retry':
      return s.phase === 'failed' ? settle({ ...s, error: null, progress: 0, jobId: null }) : s;
    case 'reset':
      return initialToolState(s.tool);
    case 'preview':
      return { ...s, preview: a.preview };
  }
}

export interface ToolStore {
  get(): ToolState;
  dispatch(a: ToolAction): void;
  subscribe(fn: (s: ToolState, prev: ToolState) => void): () => void;
}

export function createToolStore(tool: ToolInfo): ToolStore {
  let state = initialToolState(tool);
  const subscribers = new Set<(s: ToolState, prev: ToolState) => void>();
  return {
    get: () => state,
    dispatch(a) {
      const prev = state;
      state = reduce(state, a);
      if (state !== prev) subscribers.forEach(fn => fn(state, prev));
    },
    subscribe(fn) {
      subscribers.add(fn);
      return () => { subscribers.delete(fn); };
    },
  };
}
