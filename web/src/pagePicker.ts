import { h } from './dom';
import { normAngle } from './pageSpec';

export type PickerMode = 'select' | 'organize';

/** Page numbers are always the ORIGINAL 1-based numbers. `rotations` holds only non-zero angles (90/180/270). */
export interface PickerState {
  selected: number[];
  order: number[];
  rotations: Record<number, number>;
}

export interface PagePickerOptions {
  mode: PickerMode;
  pageCount: number;
  /** Pages 1..rendered have a thumbnail; later pages are numbered placeholders. Defaults to pageCount. */
  rendered?: number;
  thumbUrl: (n: number) => string;
  onChange: (state: PickerState) => void;
  initial?: Partial<PickerState>;
  /** Select mode: an empty selection means every page (rotate), so the summary says so. */
  emptyMeansAll?: boolean;
}

export interface PagePicker {
  el: HTMLElement;
  /** Apply state from outside (typed text) without calling onChange. */
  update(state: Partial<PickerState>): void;
  destroy(): void;
}

const MODES: Record<string, PickerMode> = { 'remove-pages': 'select', 'extract-pages': 'select', rotate: 'select', organize: 'organize' };

/** Which picker a tool gets, if any. */
export const pickerModeFor = (toolId: string): PickerMode | null => MODES[toolId] ?? null;

/** The tool options a picker writes. */
export const pickerOptionNames = (mode: PickerMode): string[] => (mode === 'organize' ? ['order', 'rotations'] : ['pages']);

export function createPagePicker(o: PagePickerOptions): PagePicker {
  const total = Math.max(0, Math.floor(o.pageCount));
  const rendered = Math.min(total, o.rendered ?? total);
  const organize = o.mode === 'organize';
  const valid = (n: number) => Number.isInteger(n) && n >= 1 && n <= total;
  const all = () => Array.from({ length: total }, (_, i) => i + 1);

  // ---- state ----
  let selected = new Set<number>();
  let order = all();
  let rotations: Record<number, number> = {};
  let anchor: number | null = null;
  let dragFrom: number | null = null;

  function apply(p: Partial<PickerState>) {
    if (p.selected) selected = new Set(p.selected.filter(valid));
    if (p.order) {
      const next = [...new Set(p.order.filter(valid))];
      order = next.length ? next : all(); // an empty order means "keep every page" (the server's default)
    }
    if (p.rotations) {
      rotations = {};
      for (const [k, v] of Object.entries(p.rotations)) {
        const a = normAngle(v);
        if (valid(Number(k)) && a) rotations[Number(k)] = a;
      }
    }
  }
  apply(o.initial ?? {});

  const snapshot = (): PickerState => ({ selected: [...selected].sort((a, b) => a - b), order: [...order], rotations: { ...rotations } });
  const emit = () => o.onChange(snapshot());

  // ---- skeleton ----
  const ac = new AbortController();
  const on = <K extends keyof HTMLElementEventMap>(el: HTMLElement, type: K, fn: (e: HTMLElementEventMap[K]) => void) =>
    el.addEventListener(type, fn, { signal: ac.signal });

  const sum = h('p', { class: 'pgsum' });
  const live = h('p', { class: 'sr', role: 'status' });
  const bar = organize
    ? h('div', { class: 'pgbar' }, h('p', { class: 'pghint' }, 'Drag pages to reorder them, or use the arrows. Page numbers are the originals.'), sum)
    : h('div', { class: 'pgbar' },
      h('button', { type: 'button', class: 'btn ghost sm', 'data-act': 'all' }, 'Select all'),
      h('button', { type: 'button', class: 'btn ghost sm', 'data-act': 'none' }, 'Select none'),
      sum);
  const grid = h('ul', { class: 'pgrid', 'aria-label': organize ? 'Pages, in order' : 'Pages' });
  const el = h('div', { class: `picker ${organize ? 'pk-organize' : 'pk-select'}` }, bar, grid, live);

  const tiles = new Map<number, HTMLLIElement>();
  const faces = new Map<number, HTMLElement>();

  function face(n: number): HTMLElement {
    if (n <= rendered) {
      return h('img', { class: 'pgimg', src: o.thumbUrl(n), alt: `Page ${n}`, loading: 'lazy', decoding: 'async', draggable: 'false' });
    }
    return h('span', { class: 'pgimg ph' }, h('span', { 'aria-hidden': 'true' }, String(n)), h('span', { class: 'sr' }, `Page ${n}`));
  }

  const ib = (act: string, cls: string, label: string) => h('button', { type: 'button', class: `ib ${cls}`, 'data-act': act, 'aria-label': label });

  for (let n = 1; n <= total; n++) {
    const f = face(n);
    faces.set(n, f);
    let li: HTMLLIElement;
    if (organize) {
      li = h('li', { class: 'pg org', 'data-page': n, draggable: 'true' },
        h('div', { class: 'thumb' }, f),
        h('div', { class: 'pgfoot' },
          h('span', { class: 'pgno', 'aria-hidden': 'true' }, String(n)),
          h('div', { class: 'pgact' },
            ib('earlier', 'left', `Move page ${n} earlier`),
            ib('later', 'right', `Move page ${n} later`),
            ib('rl', 'rl', `Rotate page ${n} left`),
            ib('rr', 'rr', `Rotate page ${n} right`),
            ib('del', 'rm', `Remove page ${n}`),
            h('button', { type: 'button', class: 'restore', 'data-act': 'restore', 'aria-label': `Restore page ${n}` }, 'Restore'))));
    } else {
      li = h('li', { class: 'pg', 'data-page': n },
        h('button', { type: 'button', class: 'pgbtn', 'aria-pressed': 'false' },
          h('span', { class: 'thumb' }, f),
          h('span', { class: 'pgno', 'aria-hidden': 'true' }, String(n)),
          h('span', { class: 'tick', 'aria-hidden': 'true' })));
    }
    tiles.set(n, li);
    grid.append(li);
  }

  // ---- painting ----
  function paint() {
    if (!organize) {
      for (const [n, li] of tiles) {
        const on_ = selected.has(n);
        li.classList.toggle('sel', on_);
        li.firstElementChild!.setAttribute('aria-pressed', String(on_));
      }
      sum.textContent = !selected.size && o.emptyMeansAll ? 'All pages will turn' : `${selected.size} of ${total} selected`;
      return;
    }
    const inOrder = new Set(order);
    const wanted = [...order, ...all().filter(n => !inOrder.has(n))].map(n => tiles.get(n)!);
    const current = [...grid.children];
    if (wanted.some((li, i) => current[i] !== li)) {
      // Moving nodes drops focus: put it back on the same control.
      const active = el.ownerDocument.activeElement as HTMLElement | null;
      const keep = active && grid.contains(active) ? active : null;
      grid.append(...wanted);
      keep?.focus();
    }
    order.forEach((n, i) => {
      const li = tiles.get(n)!;
      li.classList.remove('deleted');
      li.draggable = true;
      btn(n, 'earlier').disabled = i === 0;
      btn(n, 'later').disabled = i === order.length - 1;
      btn(n, 'del').disabled = order.length === 1;
    });
    for (const [n, li] of tiles) {
      const gone = !inOrder.has(n);
      li.classList.toggle('deleted', gone);
      li.draggable = !gone;
      for (const b of li.querySelectorAll<HTMLButtonElement>('.ib')) b.hidden = gone;
      btn(n, 'restore').hidden = !gone;
      const f = faces.get(n)!;
      f.classList.remove('rot-90', 'rot-180', 'rot-270');
      if (rotations[n]) f.classList.add(`rot-${rotations[n]}`);
    }
    sum.textContent = order.length === total ? `${total} ${total === 1 ? 'page' : 'pages'}` : `${order.length} of ${total} pages kept`;
  }

  const btn = (n: number, act: string) => tiles.get(n)!.querySelector<HTMLButtonElement>(`button[data-act="${act}"]`)!;
  const usable = (b: HTMLButtonElement | null) => !!b && !b.disabled && !b.hidden;
  const focusFirst = (n: number, ...acts: string[]) => {
    for (const a of acts) {
      const b = btn(n, a);
      if (usable(b)) return b.focus();
    }
  };

  // ---- actions ----
  function toggle(n: number, range: boolean) {
    const value = !selected.has(n);
    if (range && anchor !== null) {
      const [a, b] = anchor < n ? [anchor, n] : [n, anchor];
      for (let p = a; p <= b; p++) (value ? selected.add(p) : selected.delete(p));
    } else {
      (value ? selected.add(n) : selected.delete(n));
      anchor = n;
    }
    paint();
    emit();
  }

  function move(n: number, to: number) {
    const from = order.indexOf(n);
    if (from < 0 || to < 0 || to >= order.length || from === to) return;
    order.splice(from, 1);
    order.splice(to, 0, n);
    live.textContent = `Page ${n} moved to position ${to + 1}.`;
  }

  function act(n: number, a: string) {
    const i = order.indexOf(n);
    switch (a) {
      case 'earlier': move(n, i - 1); break;
      case 'later': move(n, i + 1); break;
      case 'rl':
      case 'rr': {
        const angle = normAngle((rotations[n] ?? 0) + (a === 'rr' ? 90 : -90));
        if (angle) rotations[n] = angle;
        else delete rotations[n];
        live.textContent = `Page ${n} turned to ${angle}°.`;
        break;
      }
      case 'del':
        if (order.length <= 1 || i < 0) return;
        order.splice(i, 1);
        live.textContent = `Page ${n} removed.`;
        break;
      case 'restore':
        if (i >= 0) return;
        order.push(n);
        live.textContent = `Page ${n} restored at the end.`;
        break;
      default: return;
    }
    paint();
    if (a === 'earlier') focusFirst(n, 'earlier', 'later');
    else if (a === 'later') focusFirst(n, 'later', 'earlier');
    else if (a === 'del') focusFirst(n, 'restore');
    else if (a === 'restore') focusFirst(n, 'del', 'earlier');
    emit();
  }

  // ---- events (delegated; all removed by destroy) ----
  const pageOf = (t: EventTarget | null) => {
    const li = (t as Element | null)?.closest?.<HTMLElement>('li.pg');
    return li && grid.contains(li) ? Number(li.dataset.page) : null;
  };

  on(el, 'click', e => {
    const b = (e.target as Element).closest<HTMLButtonElement>('button');
    if (!b || !el.contains(b) || b.disabled) return;
    const what = b.dataset.act;
    if (what === 'all' || what === 'none') {
      selected = new Set(what === 'all' ? all() : []);
      anchor = null;
      paint();
      emit();
      return;
    }
    const n = pageOf(b);
    if (n === null) return;
    if (b.classList.contains('pgbtn')) toggle(n, e.shiftKey);
    else if (what) act(n, what);
  });

  if (!organize) {
    // Handled here (not by the native click) so Shift+Space can select a range; preventDefault stops the click.
    on(grid, 'keydown', e => {
      if (e.key !== ' ' && e.key !== 'Enter') return;
      const b = (e.target as Element).closest('button.pgbtn');
      const n = pageOf(b);
      if (!b || n === null) return;
      e.preventDefault();
      if (!e.repeat) toggle(n, e.shiftKey);
    });
  } else {
    const clearMarks = () => tiles.forEach(li => li.classList.remove('over-before', 'over-after'));
    on(grid, 'dragstart', e => {
      const n = pageOf(e.target);
      if (n === null || !order.includes(n)) return e.preventDefault();
      dragFrom = n;
      tiles.get(n)!.classList.add('dragging');
      if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = 'move';
        e.dataTransfer.setData('text/plain', String(n)); // Firefox needs data to start a drag
      }
    });
    on(grid, 'dragover', e => {
      const n = pageOf(e.target);
      if (dragFrom === null || n === null || !order.includes(n)) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
      clearMarks();
      if (n !== dragFrom) tiles.get(n)!.classList.add(order.indexOf(dragFrom) > order.indexOf(n) ? 'over-before' : 'over-after');
    });
    on(grid, 'drop', e => {
      const n = pageOf(e.target);
      if (dragFrom === null || n === null || !order.includes(n)) return;
      e.preventDefault();
      e.stopPropagation();
      const from = dragFrom;
      dragFrom = null;
      clearMarks();
      if (from === n) return;
      move(from, order.indexOf(n));
      paint();
      emit();
    });
    on(grid, 'dragend', () => {
      dragFrom = null;
      tiles.forEach(li => li.classList.remove('dragging'));
      clearMarks();
    });
  }

  paint();

  return {
    el,
    update(p) {
      apply(p);
      paint();
    },
    destroy() {
      ac.abort();
      el.remove();
    },
  };
}
