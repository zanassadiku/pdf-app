import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createPagePicker, pickerModeFor } from './pagePicker';
import type { PickerState } from './pagePicker';

const url = (n: number) => `/api/jobs/j1/pages/${n}`;
let root: HTMLElement;
beforeEach(() => {
  document.body.replaceChildren();
  root = document.createElement('div');
  document.body.append(root);
});

function mount(mode: 'select' | 'organize', pageCount = 6, extra: { rendered?: number } = {}) {
  const onChange = vi.fn<(s: PickerState) => void>();
  const picker = createPagePicker({ mode, pageCount, thumbUrl: url, onChange, ...extra });
  root.append(picker.el);
  return { picker, onChange, last: () => onChange.mock.calls.at(-1)![0] };
}
const tile = (n: number) => root.querySelector<HTMLElement>(`[data-page="${n}"]`)!;
const toggle = (n: number) => tile(n).querySelector<HTMLButtonElement>('button.pgbtn')!;
const act = (n: number, a: string) => tile(n).querySelector<HTMLButtonElement>(`button[data-act="${a}"]`)!;
const shown = () => [...root.querySelectorAll<HTMLElement>('.pg:not(.deleted)')].map(li => Number(li.dataset.page));

describe('pickerModeFor', () => {
  it('maps the page tools to a mode, others to null', () => {
    expect(pickerModeFor('remove-pages')).toBe('select');
    expect(pickerModeFor('extract-pages')).toBe('select');
    expect(pickerModeFor('rotate')).toBe('select');
    expect(pickerModeFor('organize')).toBe('organize');
    expect(pickerModeFor('merge')).toBeNull();
  });
});

describe('createPagePicker: select mode', () => {
  it('renders one toggle per page with lazy thumbnails and alt text', () => {
    mount('select', 5);
    const buttons = root.querySelectorAll('button.pgbtn');
    expect(buttons).toHaveLength(5);
    const img = toggle(3).querySelector('img')!;
    expect(img.getAttribute('alt')).toBe('Page 3');
    expect(img.getAttribute('loading')).toBe('lazy');
    expect(img.getAttribute('src')).toBe('/api/jobs/j1/pages/3');
    expect(toggle(3).getAttribute('aria-pressed')).toBe('false');
    expect(root.querySelector('[style]')).toBeNull();
  });

  it('click toggles and reports the sorted selection', () => {
    const { onChange, last } = mount('select');
    toggle(4).click();
    toggle(2).click();
    expect(toggle(4).getAttribute('aria-pressed')).toBe('true');
    expect(tile(4).classList.contains('sel')).toBe(true);
    expect(last().selected).toEqual([2, 4]);
    toggle(4).click();
    expect(toggle(4).getAttribute('aria-pressed')).toBe('false');
    expect(last().selected).toEqual([2]);
    expect(onChange).toHaveBeenCalledTimes(3);
  });

  it('shift-click selects the range from the last clicked page', () => {
    const { last } = mount('select', 8);
    toggle(2).click();
    toggle(5).dispatchEvent(new MouseEvent('click', { bubbles: true, shiftKey: true }));
    expect(last().selected).toEqual([2, 3, 4, 5]);
    // backwards too
    toggle(7).click();
    toggle(6).dispatchEvent(new MouseEvent('click', { bubbles: true, shiftKey: true }));
    expect(last().selected).toEqual([2, 3, 4, 5, 6, 7]);
  });

  it('keyboard Space and Enter toggle (once each)', () => {
    const { last, onChange } = mount('select');
    const space = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true });
    toggle(3).dispatchEvent(space);
    expect(space.defaultPrevented).toBe(true); // so the native button click does not toggle it back
    expect(last().selected).toEqual([3]);
    toggle(3).dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
    expect(last().selected).toEqual([]);
    expect(onChange).toHaveBeenCalledTimes(2);
  });

  it('Select all and Select none', () => {
    const { last } = mount('select', 4);
    const btn = (t: string) => [...root.querySelectorAll('button')].find(b => b.textContent === t)!;
    btn('Select all').click();
    expect(last().selected).toEqual([1, 2, 3, 4]);
    expect([...root.querySelectorAll('button.pgbtn')].every(b => b.getAttribute('aria-pressed') === 'true')).toBe(true);
    btn('Select none').click();
    expect(last().selected).toEqual([]);
  });

  it('pages beyond the rendered count are numbered placeholders with no image request', () => {
    mount('select', 5, { rendered: 3 });
    expect(toggle(3).querySelector('img')).not.toBeNull();
    expect(toggle(4).querySelector('img')).toBeNull();
    expect(toggle(4).querySelector('.ph [aria-hidden="true"]')!.textContent).toBe('4');
    expect(toggle(4).textContent).toContain('Page 4');
    expect(root.querySelectorAll('img')).toHaveLength(3);
  });

  it('update() sets the selection without calling onChange', () => {
    const { picker, onChange } = mount('select');
    picker.update({ selected: [1, 6, 99] });
    expect(toggle(1).getAttribute('aria-pressed')).toBe('true');
    expect(toggle(6).getAttribute('aria-pressed')).toBe('true');
    expect(toggle(2).getAttribute('aria-pressed')).toBe('false');
    expect(onChange).not.toHaveBeenCalled();
  });

  it('destroy removes listeners: clicks and keys afterwards do nothing', () => {
    const { picker, onChange } = mount('select');
    const b = toggle(2);
    picker.destroy();
    b.click();
    b.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true }));
    expect(onChange).not.toHaveBeenCalled();
    expect(picker.el.isConnected).toBe(false);
  });
});

describe('createPagePicker: organize mode', () => {
  it('starts with every page in order and labelled controls', () => {
    mount('organize', 4);
    expect(shown()).toEqual([1, 2, 3, 4]);
    expect(act(2, 'later').getAttribute('aria-label')).toBe('Move page 2 later');
    expect(act(2, 'del').getAttribute('aria-label')).toBe('Remove page 2');
    expect(act(1, 'earlier').disabled).toBe(true);
    expect(act(4, 'later').disabled).toBe(true);
    expect(tile(1).querySelector('img')!.getAttribute('alt')).toBe('Page 1');
  });

  it('move later swaps with the next page; move earlier undoes it', () => {
    const { last } = mount('organize', 4);
    act(2, 'later').click();
    expect(last().order).toEqual([1, 3, 2, 4]);
    expect(shown()).toEqual([1, 3, 2, 4]);
    act(2, 'earlier').click();
    expect(last().order).toEqual([1, 2, 3, 4]);
  });

  it('focus stays on the moved page', () => {
    mount('organize', 4);
    act(2, 'later').focus();
    act(2, 'later').click();
    expect(document.activeElement).toBe(act(2, 'later'));
    act(2, 'later').click(); // now last: the button disables, focus moves to its sibling
    expect(act(2, 'later').disabled).toBe(true);
    expect(document.activeElement).toBe(act(2, 'earlier'));
  });

  it('delete removes from the order; restore brings it back at the end; the last page cannot go', () => {
    const { last } = mount('organize', 3);
    act(2, 'del').click();
    expect(last().order).toEqual([1, 3]);
    expect(tile(2).classList.contains('deleted')).toBe(true);
    act(2, 'restore').click();
    expect(last().order).toEqual([1, 3, 2]);
    act(1, 'del').click();
    act(3, 'del').click();
    expect(last().order).toEqual([2]);
    expect(act(2, 'del').disabled).toBe(true);
  });

  it('rotate right cycles 0 → 90 → 180 → 270 → 0 with a class, never a style', () => {
    const { last } = mount('organize', 2);
    const img = () => tile(1).querySelector('img')!;
    const seen: Array<number | undefined> = [];
    for (let i = 0; i < 4; i++) {
      act(1, 'rr').click();
      seen.push(last().rotations[1]);
      if (i < 3) expect(img().classList.contains(`rot-${(i + 1) * 90}`)).toBe(true);
    }
    expect(seen).toEqual([90, 180, 270, undefined]);
    expect(img().className).not.toMatch(/rot-/);
    act(1, 'rl').click();
    expect(last().rotations).toEqual({ 1: 270 });
    expect(img().classList.contains('rot-270')).toBe(true);
    expect(root.querySelector('[style]')).toBeNull();
  });

  it('drag and drop moves a page to the drop target', () => {
    const { last } = mount('organize', 4);
    const fire = (el: HTMLElement, type: string) => el.dispatchEvent(new Event(type, { bubbles: true, cancelable: true }));
    fire(tile(4), 'dragstart');
    fire(tile(1), 'dragover');
    fire(tile(1), 'drop');
    fire(tile(4), 'dragend');
    expect(last().order).toEqual([4, 1, 2, 3]);
  });

  it('update() applies typed order and rotations without onChange', () => {
    const { picker, onChange } = mount('organize', 4);
    picker.update({ order: [3, 1], rotations: { 3: 90 } });
    expect(shown()).toEqual([3, 1]);
    expect(tile(2).classList.contains('deleted')).toBe(true);
    expect(tile(3).querySelector('img')!.classList.contains('rot-90')).toBe(true);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('destroy removes listeners', () => {
    const { picker, onChange } = mount('organize', 3);
    const b = act(1, 'later');
    const li = tile(1);
    picker.destroy();
    b.click();
    li.dispatchEvent(new Event('dragstart', { bubbles: true }));
    expect(onChange).not.toHaveBeenCalled();
  });
});
