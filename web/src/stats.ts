import { h } from './dom';

export interface SiteStats { files: number; bytes: number; since: number | null }

export async function fetchStats(): Promise<SiteStats> {
  const res = await fetch('/api/stats');
  if (!res.ok) throw new Error(`stats ${res.status}`);
  const b = (await res.json()) as Partial<SiteStats>;
  return { files: Number(b.files) || 0, bytes: Number(b.bytes) || 0, since: typeof b.since === 'number' ? b.since : null };
}

const UNITS = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
/** 1536 -> "1.5 KB", 26e15 -> "23 PB": one decimal under 10, whole numbers above. */
export function formatData(n: number): string {
  let v = Math.max(0, n);
  let i = 0;
  while (v >= 1024 && i < UNITS.length - 1) { v /= 1024; i++; }
  return i === 0 ? `${Math.round(v)} B` : `${v < 10 ? v.toFixed(1) : Math.round(v)} ${UNITS[i]}`;
}
export const formatCount = (n: number) => Math.round(n).toLocaleString('en-US');
export const sinceLabel = (t: number | null) =>
  t === null ? '' : `Counting since ${new Date(t * 1000).toLocaleDateString('en-US', { month: 'long', year: 'numeric' })}`;

/**
 * "1,234 files converted — 2.1 GB of data processed — and counting."
 * Hidden until the totals arrive, and stays hidden if nothing has been converted yet or the request fails.
 * The numbers count up from zero (pass animate: false to show them at once), unless the visitor prefers reduced motion.
 */
export function renderStatsBand(load: () => Promise<SiteStats>, opts: { animate?: boolean; win?: Window } = {}): HTMLElement {
  const win = opts.win ?? window;
  const files = h('strong', {});
  const data = h('strong', {});
  const noun = h('span', {});
  const since = h('p', { class: 'stats-since' });
  const band = h('section', { class: 'statsband', 'aria-label': 'Usage so far', hidden: true },
    since,
    h('p', { class: 'stats-line' }, files, noun, ' — ', data, ' of data processed — and counting.'));

  const paint = (f: number, b: number) => { files.textContent = formatCount(f); data.textContent = formatData(b); };
  load().then(s => {
    if (s.files < 1) return;
    noun.textContent = s.files === 1 ? ' file converted' : ' files converted';
    since.textContent = sinceLabel(s.since);
    band.hidden = false;
    const still = opts.animate === false || win.matchMedia?.('(prefers-reduced-motion: reduce)').matches || typeof win.requestAnimationFrame !== 'function';
    if (still) return paint(s.files, s.bytes);
    const start = win.performance.now();
    const ms = 1400;
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / ms);
      const e = 1 - (1 - t) ** 3; // ease out
      paint(s.files * e, s.bytes * e);
      if (t < 1 && band.isConnected) win.requestAnimationFrame(step);
      else paint(s.files, s.bytes);
    };
    paint(0, 0);
    win.requestAnimationFrame(step);
  }, () => { /* no stats, no band */ });
  return band;
}
