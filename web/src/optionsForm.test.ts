import { describe, expect, it, vi } from 'vitest';
import { renderOptions } from './optionsForm';
import { opt, splitTool } from './toolFixtures';

const control = (el: HTMLElement, name: string) => el.querySelector<HTMLInputElement & HTMLSelectElement>(`[name="${name}"]`)!;
const labelFor = (el: HTMLElement, c: HTMLElement) => el.querySelector(`label[for="${c.id}"]`)?.textContent;
const type = (c: HTMLInputElement, v: string) => { c.value = v; c.dispatchEvent(new Event('input', { bubbles: true })); };

describe('renderOptions', () => {
  it('renders one labelled control per kind', () => {
    const el = renderOptions([
      opt({ name: 'n', label: 'Count', kind: 'int', min: 1, max: 9 }),
      opt({ name: 'f', label: 'Margin', kind: 'float', min: 0 }),
      opt({ name: 'b', label: 'Straighten', kind: 'bool' }),
      opt({ name: 't', label: 'Text', kind: 'text', max_len: 60 }),
      opt({ name: 'p', label: 'Password', kind: 'password', max_len: 128 }),
      opt({ name: 's', label: 'Position', kind: 'select', choices: ['bottom-center', 'top-left'] }),
      opt({ name: 'g', label: 'Pages', kind: 'pages', help: 'For example 2,4-6.' }),
    ], {}, vi.fn());
    expect(control(el, 'n')).toMatchObject({ type: 'number', min: '1', max: '9', step: '1' });
    expect(control(el, 'f')).toMatchObject({ type: 'number', min: '0', step: 'any' });
    expect(control(el, 'b').type).toBe('checkbox');
    expect(control(el, 't')).toMatchObject({ type: 'text', maxLength: 60 });
    expect(control(el, 'p')).toMatchObject({ type: 'password', maxLength: 128 });
    expect(control(el, 'p').getAttribute('autocomplete')).toBe('new-password');
    expect(control(el, 's').tagName).toBe('SELECT');
    expect([...control(el, 's').options].map(o => [o.value, o.textContent])).toEqual([['bottom-center', 'Bottom Center'], ['top-left', 'Top Left']]);
    expect(control(el, 'g')).toMatchObject({ type: 'text', placeholder: '1-3,5,8-' });
    for (const [name, label] of [['n', 'Count'], ['f', 'Margin'], ['b', 'Straighten'], ['t', 'Text'], ['p', 'Password'], ['s', 'Position'], ['g', 'Pages']]) {
      expect(labelFor(el, control(el, name!))).toContain(label);
    }
  });

  it('links help text with aria-describedby and marks required fields', () => {
    const el = renderOptions([opt({ name: 'g', label: 'Pages', kind: 'pages', required: true, help: 'For example 2,4-6.' })], {}, vi.fn());
    const c = control(el, 'g');
    const help = document.getElementById(c.getAttribute('aria-describedby')!) ?? el.querySelector(`#${c.getAttribute('aria-describedby')}`);
    expect(help!.textContent).toBe('For example 2,4-6.');
    expect(c.required).toBe(true);
    expect(labelFor(el, c)).toContain('required');
  });

  it('shows initial values', () => {
    const el = renderOptions(splitTool.options, { mode: 'every', ranges: '1-2', every: 3 }, vi.fn());
    expect(control(el, 'mode').value).toBe('every');
    expect(control(el, 'ranges').value).toBe('1-2');
    expect(control(el, 'every').value).toBe('3');
  });

  it('reports typed values: numbers as numbers, empty as undefined, booleans, strings', () => {
    const onChange = vi.fn();
    const el = renderOptions([
      opt({ name: 'n', kind: 'int' }), opt({ name: 'f', kind: 'float' }), opt({ name: 'b', kind: 'bool' }),
      opt({ name: 't', kind: 'text' }), opt({ name: 's', kind: 'select', choices: ['90', '180'] }),
    ], {}, onChange);
    document.body.replaceChildren(el); // checkbox activation only fires change events when connected
    type(control(el, 'n'), '12');
    expect(onChange).toHaveBeenLastCalledWith('n', 12);
    type(control(el, 'n'), '');
    expect(onChange).toHaveBeenLastCalledWith('n', undefined);
    type(control(el, 'f'), '2.5');
    expect(onChange).toHaveBeenLastCalledWith('f', 2.5);
    const box = control(el, 'b');
    box.click();
    expect(onChange).toHaveBeenLastCalledWith('b', true);
    type(control(el, 't'), 'DRAFT');
    expect(onChange).toHaveBeenLastCalledWith('t', 'DRAFT');
    const sel = control(el, 's');
    sel.value = '180';
    sel.dispatchEvent(new Event('change', { bubbles: true }));
    expect(onChange).toHaveBeenLastCalledWith('s', '180');
  });

  it('password show/hide toggle', () => {
    const onChange = vi.fn();
    const el = renderOptions([opt({ name: 'p', label: 'Password', kind: 'password' })], {}, onChange);
    const input = control(el, 'p');
    const toggle = el.querySelector<HTMLButtonElement>('button')!;
    expect(toggle.type).toBe('button');
    expect(toggle.getAttribute('aria-pressed')).toBe('false');
    expect(toggle.getAttribute('aria-controls')).toBe(input.id);
    toggle.click();
    expect(input.type).toBe('text');
    expect(toggle.getAttribute('aria-pressed')).toBe('true');
    toggle.click();
    expect(input.type).toBe('password');
    type(input, 'pw');
    expect(onChange).toHaveBeenLastCalledWith('p', 'pw');
  });

  it('shows only the option matching the chosen select value (split mode)', () => {
    const el = renderOptions(splitTool.options, { mode: 'ranges', ranges: '', every: 1 }, vi.fn());
    const field = (n: string) => control(el, n).closest<HTMLElement>('.opt')!;
    expect(field('ranges').hidden).toBe(false);
    expect(field('every').hidden).toBe(true);
    expect(field('mode').hidden).toBe(false);
    const sel = control(el, 'mode');
    sel.value = 'every';
    sel.dispatchEvent(new Event('change', { bubbles: true }));
    expect(field('ranges').hidden).toBe(true);
    expect(field('every').hidden).toBe(false);
  });

  it('gives each control a unique id even when two forms exist', () => {
    const a = renderOptions([opt({ name: 'p', kind: 'text' })], {}, vi.fn());
    const b = renderOptions([opt({ name: 'p', kind: 'text' })], {}, vi.fn());
    expect(control(a, 'p').id).not.toBe(control(b, 'p').id);
  });
});
