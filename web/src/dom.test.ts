import { describe, expect, it, vi } from 'vitest';
import { h } from './dom';

describe('h', () => {
  it('builds elements with attributes and text children', () => {
    const el = h('a', { href: '/x', class: 'btn', hidden: false, 'data-n': 3 }, 'Go');
    expect(el.outerHTML).toBe('<a href="/x" class="btn" data-n="3">Go</a>');
  });
  it('treats strings as text, never markup', () => {
    const el = h('p', {}, '<img src=x onerror=alert(1)>');
    expect(el.querySelector('img')).toBeNull();
    expect(el.textContent).toBe('<img src=x onerror=alert(1)>');
  });
  it('wires on* attributes as listeners', () => {
    const fn = vi.fn();
    h('button', { onclick: fn }).click();
    expect(fn).toHaveBeenCalledOnce();
  });
  it('refuses style attributes (blocked by the CSP)', () => {
    expect(() => h('div', { style: 'color:red' })).toThrow(/style/);
  });
});
