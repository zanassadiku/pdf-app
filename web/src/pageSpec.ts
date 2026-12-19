/**
 * Page-spec strings, matching the backend grammar (backend/app/pdftools/pages.py): comma-separated parts, each
 * `N`, `A-B` (A <= B), `A-` (to the end) or `-B` (from 1); whitespace inside a part is ignored. Rotations
 * (organize.py) are `page:angle` parts with angle in ±90/180/270.
 */

const isPage = (n: number) => Number.isInteger(n) && n >= 1;

/** Collapse runs where each page is one more than the previous: [3,4,5,1] -> "3-5,1". */
function collapse(pages: number[]): string {
  const parts: string[] = [];
  for (let i = 0; i < pages.length;) {
    let j = i;
    while (j + 1 < pages.length && pages[j + 1] === pages[j]! + 1) j++;
    parts.push(j === i ? String(pages[i]) : `${pages[i]}-${pages[j]}`);
    i = j + 1;
  }
  return parts.join(',');
}

/** A set of pages: sorted, unique, ranges collapsed. [1,2,3,5,8,9] -> "1-3,5,8-9". */
export const toSpec = (pages: number[]): string => collapse([...new Set(pages.filter(isPage))].sort((a, b) => a - b));

/** A page order: kept as given, only ascending consecutive runs collapse. [3,4,5,1] -> "3-5,1". */
export const orderToSpec = (order: number[]): string => collapse(order.filter(isPage));

/** Normalise any multiple of 90 to 0, 90, 180 or 270. */
export const normAngle = (deg: number) => (((Math.round(deg / 90) * 90) % 360) + 360) % 360;

/** {1:90, 4:270} -> "1:90,4:-90". Angle 0 is left out; 270 is sent as -90. */
export function rotationsToSpec(rot: Record<number, number>): string {
  return Object.entries(rot)
    .map(([p, a]) => [Number(p), normAngle(a)] as const)
    .filter(([p, a]) => isPage(p) && a !== 0)
    .sort(([a], [b]) => a - b)
    .map(([p, a]) => `${p}:${a === 270 ? -90 : a}`)
    .join(',');
}

const PART = /^(?:(\d+)|(\d+)-(\d*)|-(\d+))$/;

/**
 * Typed pages -> page numbers in the given order, without duplicates. Empty text is []. null when the server
 * would refuse it (bad syntax, page 0, a reversed range, or a page past `total`).
 */
export function parsePages(text: string, total: number): number[] | null {
  if (!text.trim()) return [];
  const out: number[] = [];
  const seen = new Set<number>();
  for (const raw of text.split(',')) {
    const m = PART.exec(raw.replace(/\s+/g, ''));
    if (!m) return null;
    let a: number, b: number;
    if (m[1]) a = b = Number(m[1]);
    else if (m[2]) { a = Number(m[2]); b = m[3] ? Number(m[3]) : total; }
    else { a = 1; b = Number(m[4]); }
    if (a < 1 || b < a || b > total) return null;
    for (let p = a; p <= b; p++) if (!seen.has(p)) { seen.add(p); out.push(p); }
  }
  return out;
}

const ROT = /^(\d+):(-?(?:90|180|270))$/;

/** Typed rotations ("3:90,5:-90") -> {3: 90, 5: 270}. Empty text is {}; null when invalid or out of range. */
export function parseRotations(text: string, total: number): Record<number, number> | null {
  const out: Record<number, number> = {};
  if (!text.trim()) return out;
  for (const raw of text.split(',')) {
    const m = ROT.exec(raw.trim());
    if (!m) return null;
    const page = Number(m[1]);
    if (page < 1 || page > total) return null;
    out[page] = normAngle(Number(m[2]));
  }
  return out;
}
