import { h } from './dom';
import { formatBytes } from './formats';

export interface FileListHandlers {
  onRemove(index: number): void;
  onMove(from: number, to: number): void;
  /** Where to announce moves. Defaults to the list's own role="status" element. */
  announce?(message: string): void;
  /** Whether a file is new since the last render (only new items play the entrance). Defaults to all. */
  isNew?(file: File): boolean;
}

const pad = (n: number) => String(n).padStart(2, '0');
const extOf = (name: string) => {
  const m = /\.([a-z0-9]{1,5})$/i.exec(name);
  return m ? m[1]!.toUpperCase().slice(0, 4) : 'FILE';
};

/** The chosen files, in order. Names are untrusted: they only ever become text nodes. */
export function renderFileList(files: File[], ordered: boolean, on: FileListHandlers): HTMLElement {
  const status = h('p', { class: 'sr', role: 'status' });
  const say = (message: string) => (on.announce ? on.announce(message) : (status.textContent = message));
  const move = (from: number, to: number) => {
    on.onMove(from, to);
    say(`Moved ${files[from]!.name} to position ${to + 1}`);
  };

  let dragFrom: number | null = null;
  const items: HTMLLIElement[] = [];
  const clearMarks = () => items.forEach(li => li.classList.remove('over-before', 'over-after'));

  let fresh = 0;
  files.forEach((file, i) => {
    const name = file.name;
    const last = i === files.length - 1;
    const controls: HTMLElement[] = [];
    if (ordered) {
      controls.push(
        h('button', { type: 'button', class: 'ib up', 'data-act': 'up', 'data-i': i, 'aria-label': `Move ${name} up`, disabled: i === 0, onclick: () => move(i, i - 1) }),
        h('button', { type: 'button', class: 'ib down', 'data-act': 'down', 'data-i': i, 'aria-label': `Move ${name} down`, disabled: last, onclick: () => move(i, i + 1) }),
      );
    }
    controls.push(h('button', { type: 'button', class: 'ib rm', 'data-act': 'rm', 'data-i': i, 'aria-label': `Remove ${name}`, onclick: () => on.onRemove(i) }));

    const li = h('li', { class: ordered ? 'fitem ordered' : 'fitem', draggable: ordered ? 'true' : undefined },
      ordered ? h('span', { class: 'grip', 'aria-hidden': 'true' }) : null,
      h('span', { class: 'fpos', 'aria-hidden': 'true' }, pad(i + 1)),
      h('span', { class: 'fico', 'aria-hidden': 'true' }, extOf(name)),
      h('span', { class: 'finfo' }, h('span', { class: 'fname' }, name), h('span', { class: 'fsize' }, formatBytes(file.size))),
      h('span', { class: 'fact' }, ...controls));
    if (on.isNew?.(file) ?? true) {
      li.classList.add('enter');
      li.style.setProperty('--i', String(fresh++));
    }

    if (ordered) {
      li.addEventListener('dragstart', e => {
        dragFrom = i;
        li.classList.add('dragging');
        if (e.dataTransfer) {
          e.dataTransfer.effectAllowed = 'move';
          e.dataTransfer.setData('text/plain', String(i)); // Firefox needs data to start a drag
        }
      });
      li.addEventListener('dragover', e => {
        if (dragFrom === null) return; // not one of ours (e.g. files from the desktop)
        e.preventDefault();
        if (e.dataTransfer) e.dataTransfer.dropEffect = 'move';
        clearMarks();
        if (dragFrom !== i) li.classList.add(dragFrom > i ? 'over-before' : 'over-after');
      });
      li.addEventListener('dragleave', () => li.classList.remove('over-before', 'over-after'));
      li.addEventListener('drop', e => {
        if (dragFrom === null) return;
        e.preventDefault();
        e.stopPropagation();
        const from = dragFrom;
        dragFrom = null;
        clearMarks();
        if (from !== i) move(from, i);
      });
      li.addEventListener('dragend', () => {
        dragFrom = null;
        li.classList.remove('dragging');
        clearMarks();
      });
    }
    items.push(li);
  });

  const label = ordered ? 'Chosen files, in order' : 'Chosen files';
  return h('div', { class: 'files' }, h('ol', { class: 'flist', 'aria-label': label }, ...items), status);
}
