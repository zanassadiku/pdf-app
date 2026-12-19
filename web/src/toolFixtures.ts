import type { ToolInfo, ToolOpt } from './tools-types';

/** Option builder for unit tests (mirrors one entry of GET /api/tools `options`). */
export const opt = (o: Partial<ToolOpt> & Pick<ToolOpt, 'name' | 'kind'>): ToolOpt => ({
  label: o.name, default: null, min: null, max: null, choices: [], required: false, help: '', max_len: 200, ...o,
});

const base = (o: Partial<ToolInfo> & Pick<ToolInfo, 'id' | 'title'>): ToolInfo => ({
  group: 'organize', blurb: 'A tool.', accepts: ['pdf'], min_files: 1, max_files: 1, ordered: false, note: '', options: [], ...o,
});

export const mergeTool = base({ id: 'merge', title: 'Merge PDF', blurb: 'Combine PDFs in the order you want.', min_files: 2, max_files: 3, ordered: true });
export const compressTool = base({
  id: 'compress', title: 'Compress PDF', group: 'optimize', note: 'Compression re-encodes images.',
  options: [opt({ name: 'level', label: 'Compression', kind: 'select', default: 'recommended', choices: ['low', 'recommended', 'extreme'] })],
});
export const protectTool = base({
  id: 'protect', title: 'Protect PDF', group: 'edit',
  options: [opt({ name: 'password', label: 'Password', kind: 'password', required: true, max_len: 128 })],
});
export const splitTool = base({
  id: 'split', title: 'Split PDF',
  options: [
    opt({ name: 'mode', label: 'Split by', kind: 'select', default: 'ranges', choices: ['ranges', 'every'] }),
    opt({ name: 'ranges', label: 'Pages', kind: 'pages', default: '', help: 'Each comma-separated range becomes its own file, e.g. 1-3,5,8-.' }),
    opt({ name: 'every', label: 'Pages per file', kind: 'int', default: 1, min: 1, max: 2000 }),
  ],
});

export const removePagesTool = base({
  id: 'remove-pages', title: 'Remove pages',
  options: [opt({ name: 'pages', label: 'Pages to remove', kind: 'pages', required: true, max_len: 4000, help: 'For example 2,4-6.' })],
});
export const rotateTool = base({
  id: 'rotate', title: 'Rotate PDF',
  options: [
    opt({ name: 'angle', label: 'Rotate by', kind: 'select', default: '90', choices: ['90', '180', '270'] }),
    opt({ name: 'pages', label: 'Pages', kind: 'pages', default: '', max_len: 4000, help: 'Leave empty to rotate every page.' }),
  ],
});
export const organizeTool = base({
  id: 'organize', title: 'Organize PDF',
  options: [
    opt({ name: 'order', label: 'Page order', kind: 'pages', default: '', max_len: 4000 }),
    opt({ name: 'rotations', label: 'Rotations', kind: 'text', default: '', max_len: 4000 }),
  ],
});

let clock = 1;
/** A File with a distinct lastModified unless one is given. */
export const pdf = (name: string, size = 10, lastModified = clock++) =>
  new File([new Uint8Array(size)], name, { type: 'application/pdf', lastModified });
