import { describe, expect, it, vi } from 'vitest';
import { renderFileList } from './fileList';
import { pdf } from './toolFixtures';

const handlers = () => ({ onRemove: vi.fn(), onMove: vi.fn() });
const names = (el: HTMLElement) => [...el.querySelectorAll('li .fname')].map(n => n.textContent);
const btn = (el: HTMLElement, label: string) =>
  [...el.querySelectorAll('button')].find(b => b.getAttribute('aria-label') === label) as HTMLButtonElement;

describe('renderFileList', () => {
  it('renders an ordered list in file order with human sizes', () => {
    const el = renderFileList([pdf('a.pdf', 2048), pdf('b.pdf', 10)], true, handlers());
    expect(el.querySelector('ol')).not.toBeNull();
    expect(names(el)).toEqual(['a.pdf', 'b.pdf']);
    expect(el.querySelector('li .fsize')!.textContent).toBe('2.0 KB');
  });

  it('remove and move buttons call the handlers with indexes', () => {
    const on = handlers();
    const el = renderFileList([pdf('a.pdf'), pdf('b.pdf'), pdf('c.pdf')], true, on);
    btn(el, 'Remove b.pdf').click();
    expect(on.onRemove).toHaveBeenCalledWith(1);
    btn(el, 'Move b.pdf up').click();
    expect(on.onMove).toHaveBeenCalledWith(1, 0);
    btn(el, 'Move b.pdf down').click();
    expect(on.onMove).toHaveBeenCalledWith(1, 2);
  });

  it('disables up for the first item and down for the last', () => {
    const el = renderFileList([pdf('a.pdf'), pdf('b.pdf')], true, handlers());
    expect(btn(el, 'Move a.pdf up').disabled).toBe(true);
    expect(btn(el, 'Move a.pdf down').disabled).toBe(false);
    expect(btn(el, 'Move b.pdf down').disabled).toBe(true);
  });

  it('has no move buttons and no dragging when not ordered', () => {
    const el = renderFileList([pdf('a.pdf'), pdf('b.pdf')], false, handlers());
    expect(el.querySelectorAll('button')).toHaveLength(2);
    expect(el.querySelector('li')!.getAttribute('draggable')).toBeNull();
  });

  it('renders markup in file names as text', () => {
    const el = renderFileList([pdf('<b>x</b>.pdf')], false, handlers());
    expect(names(el)).toEqual(['<b>x</b>.pdf']);
    expect(el.querySelector('b')).toBeNull();
  });

  it('announces a move in a status element', () => {
    const el = renderFileList([pdf('a.pdf'), pdf('report.pdf')], true, handlers());
    btn(el, 'Move report.pdf up').click();
    const status = el.querySelector('[role="status"]')!;
    expect(status.textContent).toBe('Moved report.pdf to position 1');
  });

  it('sends the announcement to a shared region when one is given', () => {
    const announce = vi.fn();
    const el = renderFileList([pdf('a.pdf'), pdf('b.pdf'), pdf('report.pdf')], true, { ...handlers(), announce });
    btn(el, 'Move a.pdf down').click();
    expect(announce).toHaveBeenCalledWith('Moved a.pdf to position 2');
  });

  it('reorders by drag and drop', () => {
    const on = handlers();
    const el = renderFileList([pdf('a.pdf'), pdf('b.pdf'), pdf('c.pdf')], true, on);
    const items = el.querySelectorAll('li');
    expect(items[0]!.getAttribute('draggable')).toBe('true');
    const data = new Map<string, string>();
    const dt = { setData: (k: string, v: string) => data.set(k, v), getData: (k: string) => data.get(k) ?? '', effectAllowed: '', dropEffect: '' };
    const fire = (target: Element, type: string) => {
      const e = new Event(type, { bubbles: true, cancelable: true }) as Event & { dataTransfer: typeof dt };
      Object.defineProperty(e, 'dataTransfer', { value: dt });
      target.dispatchEvent(e);
      return e;
    };
    fire(items[0]!, 'dragstart');
    expect(items[0]!.classList.contains('dragging')).toBe(true);
    expect(fire(items[2]!, 'dragover').defaultPrevented).toBe(true);
    fire(items[2]!, 'drop');
    expect(on.onMove).toHaveBeenCalledWith(0, 2);
    fire(items[0]!, 'dragend');
    expect(items[0]!.classList.contains('dragging')).toBe(false);
  });
});
