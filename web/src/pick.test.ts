import { describe, expect, it, vi } from 'vitest';
import { dropClick, pickFiles } from './pick';

const f = (n: string) => new File(['x'], n);

describe('pickFiles', () => {
  it('chooses a single file without a note', () => {
    const choose = vi.fn(), note = vi.fn();
    const a = f('a.png');
    pickFiles([a], choose, note);
    expect(choose).toHaveBeenCalledWith(a);
    expect(note).toHaveBeenCalledWith('');
  });
  it('tells the user when several files were given', () => {
    const choose = vi.fn(), note = vi.fn();
    const a = f('<b>a</b>.png');
    pickFiles([a, f('b.png')], choose, note);
    expect(choose).toHaveBeenCalledWith(a);
    expect(note).toHaveBeenCalledWith('One file at a time — using <b>a</b>.png');
  });
  it('ignores an empty list', () => {
    const choose = vi.fn();
    pickFiles([], choose, vi.fn());
    pickFiles(null, choose, vi.fn());
    expect(choose).not.toHaveBeenCalled();
  });
});

describe('dropClick', () => {
  it('opens the picker for a tap on the drop area', () => {
    const open = vi.fn();
    dropClick({ target: document.createElement('p') }, false, open);
    expect(open).toHaveBeenCalledTimes(1);
  });
  it('does not double-open from the Browse button, nor when busy', () => {
    const open = vi.fn();
    dropClick({ target: document.createElement('button') }, false, open);
    dropClick({ target: document.createElement('p') }, true, open);
    expect(open).not.toHaveBeenCalled();
  });
});
