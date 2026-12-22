import { h } from './dom';
import { OPTION_LABELS, allFormatIds, formatBytes, indexRows, optionFields } from './formats';
import type { OptionField } from './formats';
import { play, setProgress } from './motion';
import { route, scene as sceneOf, seal } from './scene';
import type { State } from './state';

export interface Handlers {
  onTarget(id: string): void;
  onOption(name: string, value: unknown): void;
  onConvert(): void;
  onBack(): void;
  onRetry(): void;
  onReset(): void;
  onReload(): void;
}

const pad = (n: number) => String(n).padStart(2, '0');
const isBusy = (s: State) => s.phase === 'uploading' || s.phase === 'converting';

function statusText(s: State): string {
  switch (s.phase) {
    case 'chosen': return `${s.file?.name ?? 'File'} selected. Choose a format.`;
    case 'ready': return `Ready to convert to ${s.target?.toUpperCase()}.`;
    case 'uploading': return 'Uploading.';
    case 'converting': return 'Converting.';
    case 'done': return 'Conversion finished. Your download is ready.';
    case 'loadFailed': return s.error ?? 'Could not load the supported formats.';
    case 'failed': return s.error ?? 'The conversion failed.';
    default: return '';
  }
}

function optionControl({ name, spec }: OptionField, on: Handlers): HTMLElement {
  const label = OPTION_LABELS[name] ?? name;
  if (spec.type === 'bool') {
    const box = h('input', { type: 'checkbox', onchange: (e: Event) => on.onOption(name, (e.target as HTMLInputElement).checked ? true : undefined) });
    return h('label', { class: 'opt check' }, box, h('span', {}, label));
  }
  if (spec.type === 'enum') {
    const select = h('select', {
      onchange: (e: Event) => on.onOption(name, (e.target as HTMLSelectElement).value || undefined),
    }, h('option', { value: '' }, 'Default'), ...(spec.values ?? []).map(v => h('option', { value: v }, v)));
    return h('label', { class: 'opt' }, h('span', {}, label), select);
  }
  const range = spec.type === 'int' && spec.min !== undefined && spec.max !== undefined ? ` (${spec.min}–${spec.max})` : '';
  const input = h('input', {
    type: 'number', placeholder: 'Default', inputmode: spec.type === 'int' ? 'numeric' : 'decimal',
    step: spec.type === 'int' ? '1' : 'any', min: spec.min, max: spec.max,
    oninput: (e: Event) => {
      const raw = (e.target as HTMLInputElement).value.trim();
      on.onOption(name, raw === '' || Number.isNaN(Number(raw)) ? undefined : Number(raw));
    },
  });
  return h('label', { class: 'opt' }, h('span', {}, label + range), input);
}

const scene = (s: State, state: string, label: string, note: string) =>
  sceneOf(s.source?.toUpperCase() ?? '', s.target?.toUpperCase() ?? '', state, label, note);

export function createView(doc: Document, on: Handlers) {
  const el = (id: string) => doc.getElementById(id) as HTMLElement;
  const drop = el('drop'), dropIco = el('drop-ico'), dropTitle = el('drop-title'), dropHint = el('drop-hint'), dropError = el('drop-error');
  const browse = el('browse') as HTMLButtonElement, index = el('index'), panel = el('panel'), status = el('status');
  let indexKey = '', panelKey = '';

  function renderDrop(s: State, prev?: State) {
    dropTitle.textContent = s.file ? s.file.name : 'Drop a file here';
    dropHint.textContent = s.file
      ? `${s.source?.toUpperCase()} · ${formatBytes(s.file.size)}`
      : s.phase === 'loading' ? 'Loading supported formats…' : 'or paste, or tap here to choose';
    dropError.textContent = s.phase === 'idle' ? (s.error ?? '') : '';
    browse.textContent = s.file ? 'Choose a different file' : 'Browse files';
    browse.disabled = isBusy(s) || !s.data;
    drop.classList.toggle('has-file', !!s.file);
    drop.classList.toggle('busy', isBusy(s));
    if (s.file) dropIco.dataset.ext = s.source?.toUpperCase() ?? '';
    else delete dropIco.dataset.ext;
    if (prev?.phase === 'idle' && s.phase === 'chosen') play(drop, 'settle');
  }

  function renderIndex(s: State) {
    const hidden = !s.data || isBusy(s) || s.phase === 'done' || s.phase === 'loadFailed';
    const interactive = !hidden && !!s.source && (s.phase === 'chosen' || s.phase === 'ready' || s.phase === 'failed');
    const key = hidden ? 'hidden' : `${interactive}|${s.source}`;
    index.hidden = hidden;
    if (!hidden && key === indexKey) {
      // Only the selection changed: update in place so focus and animation are untouched.
      for (const b of index.querySelectorAll<HTMLElement>('button[data-format]')) {
        b.setAttribute('aria-pressed', String(b.dataset.format === s.target));
      }
      return;
    }
    if (key === indexKey) return;
    indexKey = key;
    if (hidden) return;
    const data = s.data!;
    const ids = interactive ? data.targets[s.source!] ?? [] : allFormatIds(data);
    const rows = indexRows(ids, data).map((row, i) => {
      const chips = row.formats.map(id =>
        interactive
          ? h('button', { type: 'button', class: 'fmt', 'data-format': id, 'aria-pressed': String(id === s.target), onclick: () => on.onTarget(id) }, id.toUpperCase())
          : h('span', {}, id.toUpperCase()));
      const node = h('div', { class: `row g-${row.group.key}` },
        h('span', { class: 'n', 'aria-hidden': 'true' }, pad(i + 1)),
        h('div', {}, h('h3', { class: 't' }, row.group.title), h('div', { class: 'f' }, ...chips)));
      node.style.setProperty('--i', String(i));
      return node;
    });
    const lede = interactive
      ? h('p', { class: 'lede' }, `Convert ${s.source!.toUpperCase()} to…`)
      : h('p', { class: 'lede' }, 'Everything we convert');
    index.replaceChildren(lede, h('div', { class: 'grid' }, ...rows));
  }

  function buildPanel(s: State): Node[] {
    const T = s.target?.toUpperCase() ?? '';
    switch (s.phase) {
      case 'loadFailed':
        return [h('p', { class: 'fail' }, s.error ?? ''), h('div', { class: 'actions' }, h('button', { class: 'btn', type: 'button', onclick: on.onReload }, 'Try again'))];
      case 'ready': {
        const fields = s.data && s.source && s.target ? optionFields(s.source, s.target, s.data) : [];
        return [
          s.warnings.length ? h('ul', { class: 'warn' }, ...s.warnings.map(w => h('li', {}, w))) : null,
          fields.length ? h('div', { class: 'opts' }, ...fields.map(f => optionControl(f, on))) : null,
          h('div', { class: 'actions' }, h('button', { class: 'btn go', type: 'button', onclick: on.onConvert }, `Convert to ${T}`)),
        ].filter(Boolean) as Node[];
      }
      case 'uploading':
        return [scene(s, 'Uploading…', 'Upload progress', s.file?.name ?? '')];
      case 'converting':
        return [scene(s, 'Converting…', 'Conversion progress', 'Large files can take a few minutes.')];
      case 'done': {
        const stem = (s.file?.name ?? 'file').replace(/\.[^.]*$/, '') || 'file';
        return [h('div', { class: 'result' },
          seal(),
          h('p', { class: 'state' }, `${stem}.${s.target} is ready`),
          route(s.source?.toUpperCase() ?? '', T),
          s.warnings.length ? h('ul', { class: 'warn' }, ...s.warnings.map(w => h('li', {}, w))) : null,
          h('div', { class: 'actions' },
            h('a', { class: 'btn dl', href: s.downloadUrl ?? '#', download: true }, `Download ${T}`),
            h('button', { class: 'btn ghost', type: 'button', onclick: on.onReset }, 'Convert another file')),
          h('p', { class: 'note' }, 'Deleted from the server in one hour (24 hours if you are logged in).'))];
      }
      case 'failed':
        return [
          h('p', { class: 'fail' }, s.error ?? ''),
          h('div', { class: 'actions' },
            s.target ? h('button', { class: 'btn', type: 'button', onclick: on.onRetry }, 'Retry') : null,
            h('button', { class: 'btn ghost', type: 'button', onclick: on.onBack }, 'Try another format')),
        ];
      default:
        return [];
    }
  }

  function renderPanel(s: State) {
    const show = !['loading', 'idle', 'chosen'].includes(s.phase);
    panel.hidden = !show;
    const key = show ? `${s.phase}|${s.target}|${s.error}|${s.warnings.join('\u0000')}` : '';
    if (key === panelKey) return;
    panelKey = key;
    if (!show) return;
    const hadFocus = panel.contains(doc.activeElement);
    panel.replaceChildren(...buildPanel(s));
    if (hadFocus) {
      const next = panel.querySelector<HTMLElement>('button, a[href]') ?? (panel.firstElementChild as HTMLElement | null) ?? panel;
      if (!next.matches('button, a[href]')) next.setAttribute('tabindex', '-1');
      next.focus();
    }
    if (s.phase === 'done') play(panel.querySelector<HTMLElement>('.result')!, 'result');
  }

  return {
    render(s: State, prev?: State) {
      renderDrop(s, prev);
      renderIndex(s);
      renderPanel(s);
      if (s.phase === 'uploading') setProgress(panel, s.percent);
      if (s.phase === 'converting') setProgress(panel, s.progress);
      panel.querySelector('.scene')?.classList.toggle('indet', s.phase === 'converting' && s.progress <= 0);
      if (!prev || prev.phase !== s.phase) status.textContent = statusText(s);
    },
  };
}
