// @vitest-environment jsdom
import { describe, expect, it, beforeEach } from 'vitest';
import { initHeader } from './header';

const mount = () => { document.body.innerHTML = '<header class="hd"><a class="brand" href="#/">Convertly</a></header>'; };

describe('initHeader', () => {
  beforeEach(() => { mount(); Object.defineProperty(window, 'scrollY', { value: 0, configurable: true }); });

  it('toggles the scrolled class once the page is scrolled', () => {
    const stop = initHeader(window);
    const bar = document.querySelector('.hd')!;
    expect(bar.classList.contains('scrolled')).toBe(false);
    Object.defineProperty(window, 'scrollY', { value: 80, configurable: true });
    window.dispatchEvent(new Event('scroll'));
    expect(bar.classList.contains('scrolled')).toBe(true);
    stop();
  });

  it('does nothing without a header and stops listening after cleanup', () => {
    document.body.innerHTML = '';
    expect(() => initHeader(window)()).not.toThrow();
    mount();
    const stop = initHeader(window);
    stop();
    Object.defineProperty(window, 'scrollY', { value: 80, configurable: true });
    window.dispatchEvent(new Event('scroll'));
    expect(document.querySelector('.hd')!.classList.contains('scrolled')).toBe(false);
  });
});
