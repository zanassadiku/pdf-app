import { h } from './dom';
import { renderFileList } from './fileList';
import { formatBytes } from './formats';
import { play, setProgress } from './motion';
import { renderOptions } from './optionsForm';
import { createPagePicker, pickerModeFor, pickerOptionNames } from './pagePicker';
import type { PagePicker, PickerState } from './pagePicker';
import { orderToSpec, parsePages, parseRotations, rotationsToSpec, toSpec } from './pageSpec';
import { dropClick } from './pick';
import { route, scene, seal } from './scene';
import type { ToolController } from './toolController';
import { hasValue } from './toolState';
import type { ToolState, ToolStore } from './toolState';
import type { ToolInfo } from './tools-types';

const ACCEPT: Record<string, string> = { pdf: 'application/pdf,.pdf', image: 'image/*', html: '.html,.htm' };
const ONE: Record<string, string> = { pdf: 'a PDF', image: 'an image', html: 'an HTML file' };
const MANY: Record<string, string> = { pdf: 'PDFs', image: 'images', html: 'HTML files' };
const BARE: Record<string, string> = { pdf: 'PDF', image: 'image', html: 'HTML file' };

export const acceptFor = (tool: ToolInfo) => tool.accepts.map(a => ACCEPT[a] ?? `.${a}`).join(',');
const nouns = (tool: ToolInfo, table: Record<string, string>) => tool.accepts.map(a => table[a] ?? a).join(' or ');

/** "4.2 MB → 1.1 MB (74% smaller)" from a compress result's meta; null when the meta has no sizes. */
export function savedText(meta: Record<string, unknown>): string | null {
  const { before, after } = meta;
  // No gain: the server already says so in a warning, so stay quiet here.
  if (typeof before !== 'number' || typeof after !== 'number' || before <= 0 || after >= before) return null;
  return `${formatBytes(before)} → ${formatBytes(after)} (${Math.round((1 - after / before) * 100)}% smaller)`;
}

const extOf = (f: File | undefined) => (/\.([a-z0-9]{1,5})$/i.exec(f?.name ?? '')?.[1] ?? 'file').toUpperCase().slice(0, 4);
const editing = (s: ToolState) => s.phase === 'choosing' || s.phase === 'ready';
const out = (s: ToolState) => (s.output ?? 'pdf').toUpperCase();
const fromLabel = (s: ToolState) => (s.files.length > 1 ? `${s.files.length}×${extOf(s.files[0])}` : extOf(s.files[0]));
const str = (v: unknown) => (v === undefined || v === null ? '' : String(v));
const reducedMotion = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;

function whyNot(s: ToolState): string {
  const { tool, files } = s;
  if (files.length < tool.min_files) {
    if (!files.length) return tool.min_files === 1 ? `Add ${nouns(tool, ONE)} to start.` : `Add at least ${tool.min_files} ${nouns(tool, MANY)} to start.`;
    const need = tool.min_files - files.length;
    return `Add ${need} more ${need === 1 ? nouns(tool, BARE) : nouns(tool, MANY)}.`;
  }
  const missing = tool.options.find(o => o.required && !hasValue(s.options[o.name]));
  return missing ? `${missing.label} is required.` : '';
}

function statusText(s: ToolState): string {
  switch (s.phase) {
    case 'ready': return 'Ready to go.';
    case 'uploading': return 'Uploading.';
    case 'converting': return 'Working on it.';
    case 'done': return 'Done. Your download is ready.';
    case 'failed': return s.error ?? 'Something went wrong.';
    default: return '';
  }
}

export function createToolView(root: HTMLElement, ctl: ToolController, store: ToolStore) {
  const tool = store.get().tool;
  const doc = root.ownerDocument;
  const multi = tool.max_files > 1;

  // ---- static skeleton ----
  const input = h('input', { type: 'file', hidden: true, accept: acceptFor(tool), multiple: multi });
  const browse = h('button', { class: 'btn', type: 'button' }, 'Browse files');
  const dropTitle = h('h2', { id: `drop-${tool.id}` });
  const dropHint = h('p', { class: 'hint' });
  const fileNote = h('p', { class: 'fnote', role: 'status' });
  const dropIco = h('span', { class: 'drop-ico', 'aria-hidden': 'true' });
  dropIco.append(uploadIcon(doc));
  const drop = h('section', { class: 'drop tdrop', 'aria-labelledby': dropTitle.id },
    h('span', { class: 'ring', 'aria-hidden': 'true' }), dropIco,
    h('div', { class: 'dtext' }, dropTitle, dropHint, fileNote), browse, input);

  const count = h('span', { class: 'count' });
  const orderHint = h('p', { class: 'ohint' }, 'Drag to reorder, or use the arrows. Files are used top to bottom.');
  const filesWrap = h('div', { class: 'fwrap' });
  const filesBlock = h('div', { class: 'fblock' }, h('div', { class: 'bhead' }, h('h2', { class: 'blabel' }, 'Files'), count), orderHint, filesWrap);
  // Page picker (remove/extract/rotate: select; organize: order + rotations). The typed fields stay as the fallback.
  const mode = pickerModeFor(tool.id);
  const pgBody = h('div', { class: 'pgbody' });
  const pgWarn = h('p', { class: 'pgwarn', hidden: true });
  const pgBlock = mode
    ? h('div', { class: 'pgblock', hidden: true },
      h('div', { class: 'bhead' }, h('h2', { class: 'blabel' }, 'Pages')), pgBody, pgWarn)
    : null;
  const optsWrap = h('div', { class: 'owrap' });
  const optsBlock = h('div', { class: 'oblock', hidden: !tool.options.length }, h('div', { class: 'bhead' }, h('h2', { class: 'blabel' }, 'Options')), optsWrap);
  const why = h('p', { class: 'why', id: `why-${tool.id}` });
  const run = h('button', { class: 'btn go run', type: 'button', 'aria-describedby': why.id, onclick: () => ctl.start() }, tool.title);
  const bench = h('section', { class: 'bench', 'aria-label': `${tool.title} settings` }, filesBlock, pgBlock, optsBlock, h('div', { class: 'actions runbar' }, run, why));

  const panel = h('section', { class: 'panel tpanel', hidden: true });
  const status = h('div', { class: 'sr tstatus', role: 'status', 'aria-live': 'polite' });
  const page = h('section', { class: 'tpage tool' },
    h('a', { class: 'back', href: '#/' }, 'Back to all tools'),
    h('header', { class: 'thead' },
      h('h1', { class: 'headline' }, tool.title),
      h('p', { class: 'sub' }, tool.blurb),
      tool.note ? h('p', { class: 'tnote' }, tool.note) : null),
    h('div', { class: 'twork' }, drop, bench, panel),
    status);
  root.append(page);

  // ---- input: browse, drop, paste ----
  const take = (list: ArrayLike<File> | null | undefined) => {
    const files = Array.from(list ?? []);
    if (files.length && editing(store.get())) ctl.addFiles(files);
  };
  const open = () => { if (editing(store.get())) input.click(); };
  browse.addEventListener('click', open);
  input.addEventListener('change', () => {
    take(input.files);
    input.value = ''; // allow choosing the same file again
  });
  const hasFiles = (e: DragEvent) => !e.dataTransfer || [...(e.dataTransfer.types ?? [])].includes('Files');
  drop.addEventListener('dragover', e => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    drop.classList.add('over');
  });
  drop.addEventListener('dragleave', e => {
    if (!drop.contains(e.relatedTarget as Node | null)) drop.classList.remove('over');
  });
  drop.addEventListener('drop', e => {
    e.preventDefault();
    drop.classList.remove('over');
    take(e.dataTransfer?.files);
  });
  drop.addEventListener('click', e => dropClick(e, !editing(store.get()), open));
  const onPaste = (e: ClipboardEvent) => { if (page.isConnected) take(e.clipboardData?.files); };
  doc.addEventListener('paste', onPaste);

  // ---- rendering ----
  let shownFiles: File[] | null = null;
  let panelKey = '';
  const seen = new WeakSet<File>();

  function renderDrop(s: ToolState) {
    const n = s.files.length;
    const full = n >= tool.max_files;
    drop.classList.toggle('compact', n > 0);
    if (!n) {
      dropTitle.textContent = multi ? `Drop ${nouns(tool, MANY)} here` : `Drop ${nouns(tool, ONE)} here`;
      dropHint.textContent = 'or paste, or tap here to choose';
      browse.textContent = 'Browse files';
    } else if (multi) {
      dropTitle.textContent = full ? `That's the limit: ${tool.max_files} files` : `Add more ${nouns(tool, MANY)}`;
      dropHint.textContent = full ? 'Remove one to add another.' : `Up to ${tool.max_files} files. Drop, paste or browse.`;
      browse.textContent = 'Add files';
    } else {
      dropTitle.textContent = 'Want a different file?';
      dropHint.textContent = 'Drop, paste or browse to swap it.';
      browse.textContent = 'Choose another';
    }
    browse.disabled = multi && full;
    fileNote.textContent = s.fileNote ?? '';
  }

  function renderFiles(s: ToolState) {
    if (s.files === shownFiles) return;
    const prevFiles = shownFiles ?? [];
    shownFiles = s.files;
    // Remember where things were (FLIP) and which list button had focus, before the list is replaced.
    const before = new Map<File, number>();
    filesWrap.querySelectorAll<HTMLElement>('li').forEach((li, i) => { if (prevFiles[i]) before.set(prevFiles[i]!, li.getBoundingClientRect().top); });
    const active = doc.activeElement as HTMLElement | null;
    const focusAct = active && filesWrap.contains(active) ? { act: active.dataset.act, i: Number(active.dataset.i) } : null;

    filesBlock.hidden = s.files.length === 0;
    orderHint.hidden = !(tool.ordered && s.files.length > 1);
    const total = s.files.reduce((t, f) => t + f.size, 0);
    count.textContent = s.files.length ? `${s.files.length} ${s.files.length === 1 ? 'file' : 'files'} · ${formatBytes(total)}` : '';
    filesWrap.replaceChildren(renderFileList(s.files, tool.ordered, {
      onRemove: i => ctl.removeFile(i),
      onMove: (from, to) => ctl.moveFile(from, to),
      announce: message => { status.textContent = message; },
      isNew: f => !seen.has(f),
    }));
    s.files.forEach(f => seen.add(f));

    const items = [...filesWrap.querySelectorAll<HTMLElement>('li')];
    if (!reducedMotion()) {
      items.forEach((li, i) => {
        const was = before.get(s.files[i]!);
        if (was === undefined || typeof li.animate !== 'function') return;
        const dy = was - li.getBoundingClientRect().top;
        if (Math.abs(dy) > 1) li.animate([{ transform: `translateY(${dy}px)` }, { transform: 'none' }], { duration: 380, easing: 'cubic-bezier(.2,.8,.2,1)' });
      });
    }
    if (focusAct) restoreListFocus(focusAct.act, focusAct.i, items.length);
  }

  function restoreListFocus(act: string | undefined, i: number, n: number) {
    const btn = (a: string, j: number) => filesWrap.querySelector<HTMLButtonElement>(`button[data-act="${a}"][data-i="${j}"]:not(:disabled)`);
    let target: HTMLElement | null = null;
    if (act === 'up') target = btn('up', i - 1) ?? btn('down', i - 1);
    else if (act === 'down') target = btn('down', i + 1) ?? btn('up', i + 1);
    else if (n) target = btn('rm', Math.min(i, n - 1));
    (target ?? (browse.disabled ? run : browse)).focus();
  }

  function renderOptionsIfNeeded(s: ToolState, prev?: ToolState) {
    if (!tool.options.length) return;
    if (!editing(s)) {
      // Leaving the form (uploading, converting, done, failed): drop its inputs so no password value, revealed or
      // not, stays in the DOM. Try again rebuilds it from the in-memory state; done/reset already cleared that.
      optsWrap.replaceChildren();
      return;
    }
    if (prev && editing(prev)) return; // the form owns its inputs while editing; rebuilding would lose focus
    optsWrap.replaceChildren(renderOptions(tool.options, s.options, (name, value) => ctl.setOption(name, value)));
  }

  // ---- page picker ----
  const pickNames = mode ? pickerOptionNames(mode) : [];
  let picker: PagePicker | null = null;
  let pickerKey = '';
  /** Option text the picker and the form last agreed on; anything else was typed and is parsed back into the picker. */
  const synced: Record<string, string> = {};

  /** Picker -> option value and the typed field (the form owns its inputs, so its value is written here). */
  const send = (name: string, value: string) => {
    synced[name] = value;
    const field = optsWrap.querySelector<HTMLInputElement>(`input[name="${name}"]`);
    if (field && field.value !== value) field.value = value;
    if (str(store.get().options[name]) !== value) ctl.setOption(name, value);
  };
  const onPick = (p: PickerState) => {
    if (mode === 'organize') {
      send('order', orderToSpec(p.order));
      send('rotations', rotationsToSpec(p.rotations));
    } else send('pages', toSpec(p.selected));
  };

  /** Typed text -> picker state; null when the text isn't valid (the picker is then left as it was). */
  function typed(name: string, text: string, total: number): Partial<PickerState> | null {
    if (name === 'rotations') {
      const rotations = parseRotations(text, total);
      return rotations && { rotations };
    }
    const pages = parsePages(text, total);
    if (!pages) return null;
    return name === 'order' ? { order: pages } : { selected: pages };
  }

  function renderPicker(s: ToolState, prev?: ToolState) {
    if (!pgBlock) return;
    // Picker options changed from outside the form (reset when the file was swapped): show it in the typed fields.
    for (const name of pickNames) {
      if (!prev || prev.options[name] === s.options[name]) continue;
      const field = optsWrap.querySelector<HTMLInputElement>(`input[name="${name}"]`);
      if (field && field.value !== str(s.options[name])) field.value = str(s.options[name]);
    }
    const p = s.preview;
    const key = p.status === 'ready' ? `${p.jobId}|${p.pageCount}|${p.rendered}` : p.status;
    if (key !== pickerKey) {
      pickerKey = key;
      picker?.destroy();
      picker = null;
      if (p.status === 'ready') {
        const initial: Partial<PickerState> = {};
        for (const name of pickNames) {
          synced[name] = str(s.options[name]);
          Object.assign(initial, typed(name, synced[name]!, p.pageCount) ?? {});
        }
        picker = createPagePicker({
          mode: mode!, pageCount: p.pageCount, rendered: p.rendered, initial, onChange: onPick, emptyMeansAll: tool.id === 'rotate',
          thumbUrl: n => `/api/jobs/${encodeURIComponent(p.jobId)}/pages/${n}`,
        });
        pgBody.replaceChildren(picker.el);
      } else if (p.status === 'loading' || p.status === 'failed') {
        pgBody.replaceChildren(h('p', { class: `pgnote ${p.status}` },
          p.status === 'loading' ? 'Loading page previews…' : "Previews aren't available for this file."));
      } else pgBody.replaceChildren();
    } else if (picker && p.status === 'ready') {
      for (const name of pickNames) {
        const text = str(s.options[name]);
        if (text === synced[name]) continue;
        synced[name] = text;
        const next = typed(name, text, p.pageCount);
        if (next) picker.update(next);
      }
    }
    pgBlock.hidden = p.status === 'none';
    const tooLong = tool.options.find(o => pickNames.includes(o.name) && str(s.options[o.name]).length > o.max_len);
    pgWarn.hidden = !tooLong;
    pgWarn.textContent = tooLong ? `${tooLong.label} is too long to send. Pick fewer separate pages, or type ranges instead.` : '';
  }

  function buildPanel(s: ToolState): Node[] {
    switch (s.phase) {
      case 'uploading': {
        const total = s.files.reduce((t, f) => t + f.size, 0);
        return [scene(fromLabel(s), out(s), 'Uploading…', 'Upload progress', `${s.files.length} ${s.files.length === 1 ? 'file' : 'files'} · ${formatBytes(total)}`)];
      }
      case 'converting':
        return [scene(fromLabel(s), out(s), 'Working on it…', `${tool.title} progress`, 'Large files can take a few minutes.')];
      case 'done': {
        const saved = savedText(s.meta);
        return [h('div', { class: 'result' },
          seal(),
          h('p', { class: 'state' }, `Your ${out(s)} is ready`),
          route(fromLabel(s), out(s)),
          saved ? h('p', { class: 'saved' }, saved) : null,
          s.warnings.length ? h('ul', { class: 'warn' }, ...s.warnings.map(w => h('li', {}, w))) : null,
          h('div', { class: 'actions' },
            h('a', { class: 'btn dl', href: s.downloadUrl ?? '#', download: true }, `Download ${out(s)}`),
            h('button', { class: 'btn ghost', type: 'button', onclick: () => ctl.reset() }, 'Start again')),
          h('p', { class: 'note' }, 'Deleted from the server in one hour (24 hours if you are logged in).'))];
      }
      case 'failed':
        return [h('div', { class: 'tfailed' },
          h('span', { class: 'fail-ico', 'aria-hidden': 'true' }),
          h('p', { class: 'fail' }, s.error ?? ''),
          h('div', { class: 'actions' },
            h('button', { class: 'btn', type: 'button', onclick: () => ctl.retry() }, 'Try again'),
            h('button', { class: 'btn ghost', type: 'button', onclick: () => ctl.reset() }, 'Start again')))];
      default:
        return [];
    }
  }

  function renderPanel(s: ToolState) {
    panel.hidden = editing(s);
    const key = editing(s) ? '' : `${s.phase}|${s.error}|${s.downloadUrl}`;
    if (key !== panelKey) {
      panelKey = key;
      panel.replaceChildren(...buildPanel(s));
      if (s.phase === 'done') play(panel.querySelector<HTMLElement>('.result')!, 'result');
    }
    if (s.phase === 'uploading' || s.phase === 'converting') {
      setProgress(panel, s.progress);
      panel.querySelector('.scene')?.classList.toggle('indet', s.phase === 'converting' && s.progress <= 0);
      const to = panel.querySelector('.tile.to b');
      if (to && to.textContent !== out(s)) to.textContent = out(s);
    }
  }

  /** Focus that sat on something now hidden or removed goes to the obvious next control. */
  function moveFocus(s: ToolState, active: Element | null) {
    if (!active || active === doc.body) return;
    // Only our own render detaches or hides elements here, so a detached element was ours.
    const lost = !active.isConnected || (root.contains(active) && !!active.closest('[hidden]'));
    if (!lost) return;
    let target: HTMLElement | null;
    if (editing(s)) target = s.phase === 'ready' ? run : browse;
    else target = panel.querySelector<HTMLElement>('a.dl, .actions button') ?? panel.querySelector<HTMLElement>('.state');
    if (!target) return;
    if (!target.matches('button, a[href]')) target.setAttribute('tabindex', '-1');
    target.focus();
  }

  function render(s: ToolState, prev?: ToolState) {
    const active = doc.activeElement;
    const isEditing = editing(s);
    drop.hidden = !isEditing;
    bench.hidden = !isEditing;
    if (isEditing) {
      renderDrop(s);
      renderFiles(s);
      run.disabled = s.phase !== 'ready';
      why.textContent = whyNot(s);
      if (prev?.phase === 'choosing' && s.phase === 'ready') play(run, 'wake');
    }
    renderOptionsIfNeeded(s, prev);
    renderPicker(s, prev);
    renderPanel(s);
    if (!prev || prev.phase !== s.phase) {
      status.textContent = statusText(s);
      moveFocus(s, active);
    }
  }

  const unsubscribe = store.subscribe(render);
  render(store.get());

  return {
    destroy() {
      unsubscribe();
      doc.removeEventListener('paste', onPaste);
      picker?.destroy();
      picker = null;
      ctl.destroy();
    },
  };
}

function uploadIcon(doc: Document): SVGElement {
  const NS = 'http://www.w3.org/2000/svg';
  const svg = doc.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 48 48');
  svg.setAttribute('width', '48');
  svg.setAttribute('height', '48');
  svg.setAttribute('focusable', 'false');
  for (const d of ['M24 31V13m0 0-7 7m7-7 7 7', 'M13 30v4a4 4 0 0 0 4 4h14a4 4 0 0 0 4-4v-4']) {
    const p = doc.createElementNS(NS, 'path');
    p.setAttribute('d', d);
    p.setAttribute('fill', 'none');
    p.setAttribute('stroke', 'currentColor');
    p.setAttribute('stroke-width', '2.6');
    p.setAttribute('stroke-linecap', 'round');
    p.setAttribute('stroke-linejoin', 'round');
    svg.append(p);
  }
  return svg;
}
