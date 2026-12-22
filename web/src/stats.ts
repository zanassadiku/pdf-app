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

export interface StatsBandOptions {
  /** Count up from zero the first time (default true). Later rises always count up from the old number. */
  animate?: boolean;
  /** Fetch fresh totals every `everyMs` while the band is on the page, so new uploads show without a reload. */
  poll?: () => Promise<SiteStats>;
  everyMs?: number;
  win?: Window;
}

/**
 * "1,234 files uploaded — 2.1 GB of data processed — and counting."
 * Hidden until the totals arrive, and stays hidden if the first request fails. Every uploaded file counts, from the first.
 * Numbers count up (never down), unless the visitor prefers reduced motion.
 */
export function renderStatsBand(load: () => Promise<SiteStats>, opts: StatsBandOptions = {}): HTMLElement {
  const win = opts.win ?? window;
  const files = h('strong', {});
  const data = h('strong', {});
  const noun = h('span', {});
  const band = h('section', { class: 'statsband', 'aria-label': 'Usage so far', hidden: true },
    h('p', { class: 'stats-line' }, files, noun, ' — ', data, ' of data processed — and counting.'));

  let shown: SiteStats | null = null;
  let run = 0; // bumps on every new target, so an older count-up stops when a newer one starts
  const paint = (f: number, b: number) => {
    files.textContent = formatCount(f);
    noun.textContent = Math.round(f) === 1 ? ' file uploaded' : ' files uploaded';
    data.textContent = formatData(b);
  };
  const still = () => win.matchMedia?.('(prefers-reduced-motion: reduce)').matches || typeof win.requestAnimationFrame !== 'function';

  const show = (s: SiteStats, animate: boolean) => {
    const from = shown ?? { files: 0, bytes: 0, since: null };
    if (shown && s.files <= shown.files && s.bytes <= shown.bytes) return; // nothing new (never count down)
    shown = s;
    band.hidden = false;
    const me = ++run;
    if (!animate || still()) return paint(s.files, s.bytes);
    let start: number | null = null; // timed from the first frame, on the frame clock
    const ms = 1400;
    const step = (now: number) => {
      if (me !== run) return;
      start ??= now;
      const t = Math.min(1, Math.max(0, (now - start) / ms));
      const e = 1 - (1 - t) ** 3; // ease out
      paint(from.files + (s.files - from.files) * e, from.bytes + (s.bytes - from.bytes) * e);
      if (t < 1 && band.isConnected) win.requestAnimationFrame(step);
      else paint(s.files, s.bytes);
    };
    paint(from.files, from.bytes);
    win.requestAnimationFrame(step);
  };

  load().then(s => {
    show(s, opts.animate !== false);
    if (!opts.poll) return;
    const poll = opts.poll;
    const timer = win.setInterval(() => {
      if (!band.isConnected) return win.clearInterval(timer); // left the page: stop asking
      if (win.document.hidden) return; // tab in the background: skip this round
      poll().then(next => show(next, true), () => { /* try again next round */ });
    }, opts.everyMs ?? 10_000);
  }, () => { /* no stats, no band */ });
  return band;
}
