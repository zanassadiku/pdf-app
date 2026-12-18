import type { FormatsResponse, OptionSpec } from './types';

export const MIB = 1024 * 1024;

export const ALIASES: Record<string, string> = { jpeg: 'jpg', tif: 'tiff', htm: 'html', markdown: 'md', heif: 'heic' };

export interface Group {
  key: string;
  title: string;
  categories: string[];
}

export const GROUPS: Group[] = [
  { key: 'documents', title: 'Documents', categories: ['document'] },
  { key: 'images', title: 'Images', categories: ['image'] },
  { key: 'media', title: 'Audio & video', categories: ['audio', 'video'] },
  { key: 'data', title: 'Spreadsheets & data', categories: ['data'] },
];

export const OPTION_LABELS: Record<string, string> = {
  quality: 'Quality',
  lossless: 'Lossless',
  fps: 'Frames per second',
  width: 'Width (px)',
  dpi: 'Resolution (DPI)',
  page: 'Page number',
  scale: 'Scale',
  bitrate: 'Bitrate',
};

export function extensionOf(name: string): string {
  const dot = name.lastIndexOf('.');
  return dot < 0 ? '' : name.slice(dot + 1).toLowerCase();
}

/** Source format id for a file name, or null when the API cannot convert from it. */
export function sourceFormat(name: string, data: FormatsResponse): string | null {
  const ext = extensionOf(name);
  const id = ALIASES[ext] ?? ext;
  return (data.targets[id]?.length ?? 0) > 0 ? id : null;
}

export function allFormatIds(data: FormatsResponse): string[] {
  return Object.keys(data.formats);
}

export interface IndexRow {
  group: Group;
  formats: string[];
}

/** Index rows for the given format ids (API order kept), skipping groups that end up empty. */
export function indexRows(ids: string[], data: FormatsResponse): IndexRow[] {
  return GROUPS.map(group => ({
    group,
    formats: ids.filter(id => {
      const category = data.formats[id]?.category;
      return category !== undefined && group.categories.includes(category);
    }),
  })).filter(row => row.formats.length > 0);
}

export interface OptionField {
  name: string;
  spec: OptionSpec;
}

export function optionFields(source: string, target: string, data: FormatsResponse): OptionField[] {
  return Object.entries(data.options)
    .filter(([, spec]) => spec.targets.includes(target) && (!spec.sources || spec.sources.includes(source)))
    .map(([name, spec]) => ({ name, spec }));
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  const units = ['KB', 'MB', 'GB'];
  let value = n / 1024;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i++;
  }
  return `${value < 10 ? value.toFixed(1) : Math.round(value)} ${units[i]}`;
}
