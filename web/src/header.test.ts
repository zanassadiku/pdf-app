// @vitest-environment jsdom
import { describe, expect, it, beforeEach } from 'vitest';
import { initHeader } from './header';

const mount = () => {
  document.body.innerHTML =
    '<header class="hd"><nav class="nav"><a href="#/convert">Convert</a><a href="#/t/merge">Merge</a></nav></header>';
};

describe('initHeader', () => {
  beforeEach(() => { mount(); window.location.hash = ''; Object.defineProperty(window, 'scrollY', { value: 0, configurable: true }); });

  it('marks the link that matches the current hash', () => {
    window.location.hash = '#/t/merge';
    const stop = initHeader(window);
    const [convert, merge] = Array.from(document.querySelectorAll('.nav a'));
    expect(merge!.getAttribute('aria-current')).toBe('page');
    expect(convert!.hasAttribute('aria-current')).toBe(false);
    window.location.hash = '#/convert';
    window.dispatchEvent(new Event('hashchange'));
    expect(convert!.getAttribute('aria-current')).toBe('page');
    expect(merge!.hasAttribute('aria-current')).toBe(false);
    stop();
  });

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

describe('nav hover pill', () => {
  it('moves the pill to the hovered link via CSS variables and hides it on leave', () => {
    mount();
    const stop = initHeader(window);
    const nav = document.querySelector<HTMLElement>('.nav')!;
    expect(nav.querySelector('.nav-pill')).not.toBeNull();
    const second = nav.querySelectorAll('a')[1]!;
    second.dispatchEvent(new Event('mouseenter'));
    expect(nav.classList.contains('hovering')).toBe(true);
    expect(nav.style.getPropertyValue('--pill-x')).toBe('0px');
    nav.dispatchEvent(new Event('mouseleave'));
    expect(nav.classList.contains('hovering')).toBe(false);
    stop();
    expect(nav.querySelector('.nav-pill')).toBeNull();
  });

  it('shows the hovered link\'s functions in a dropdown and closes on Escape', () => {
    document.body.innerHTML =
      '<header class="hd"><nav class="nav"><a href="#/t/merge">Merge</a><a href="#/t/split">Split</a></nav></header>';
    const stop = initHeader(window);
    const nav = document.querySelector('.nav')!;
    const [merge, split] = Array.from(nav.querySelectorAll(':scope > a'));
    merge!.dispatchEvent(new MouseEvent('mouseenter'));
    const titles = () => Array.from(nav.querySelectorAll('.nav-drop strong')).map(n => n.textContent);
    expect(nav.classList.contains('hovering')).toBe(true);
    expect(titles()).toContain('Merge PDF');
    split!.dispatchEvent(new MouseEvent('mouseenter'));
    expect(titles()).toContain('Split PDF');
    expect(titles()).not.toContain('Merge PDF');
    nav.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(nav.classList.contains('hovering')).toBe(false);
    stop();
    expect(document.querySelector('.nav-drop')).toBeNull();
  });
});
