import { describe, expect, it, vi } from 'vitest';
import { renderHome, renderHowPage } from './home';
import { hashFor, parseHash } from './router';

describe('renderHome', () => {
  it('opens with a heading, then the upload card', () => {
    const el = renderHome();
    expect(el.querySelectorAll('h1')).toHaveLength(1);
    expect(el.querySelector('.hdrop h2')!.textContent).toBe('Select your file to convert');
    expect(el.querySelector('.hdrop button')!.textContent).toBe('Select file');
  });
  it('has nothing below the upload card: no catalog, privacy, tools or quality blocks', () => {
    const el = renderHome();
    expect([...el.children].map(c => c.className)).toEqual(['hero', 'hdrop']);
    expect(el.querySelectorAll('h2')).toHaveLength(1);
  });
  it('does not carry the explainer (it lives on #/how)', () => {
    expect(renderHome().querySelector('section.about')).toBeNull();
  });
});

describe('home upload card', () => {
  // jsdom has no DataTransfer: a FileList-shaped stand-in is enough for the card.
  const files = (n: number) => Object.assign(Array.from({ length: n }, (_, i) => new File(['x'], `f${i}.pdf`)), { item: () => null }) as unknown as FileList;
  it('hands dropped files to the converter', () => {
    const onFiles = vi.fn();
    const card = renderHome({ onFiles }).querySelector<HTMLElement>('.hdrop')!;
    const e = new Event('drop', { cancelable: true }) as DragEvent;
    Object.defineProperty(e, 'dataTransfer', { value: { files: files(1) } });
    card.dispatchEvent(e);
    expect(e.defaultPrevented).toBe(true);
    expect(onFiles).toHaveBeenCalledOnce();
  });
  it('Select file opens the file picker', () => {
    const el = renderHome({ onFiles: vi.fn() });
    const input = el.querySelector<HTMLInputElement>('.hdrop input[type="file"]')!;
    const click = vi.spyOn(input, 'click').mockImplementation(() => undefined);
    el.querySelector<HTMLButtonElement>('.hdrop button')!.click();
    expect(click).toHaveBeenCalledOnce();
  });
  it('ignores an empty drop', () => {
    const onFiles = vi.fn();
    const card = renderHome({ onFiles }).querySelector<HTMLElement>('.hdrop')!;
    card.dispatchEvent(new Event('drop', { cancelable: true }));
    expect(onFiles).not.toHaveBeenCalled();
  });
});

describe('explainer on the How it works page', () => {
  const about = (el: HTMLElement) => el.querySelector('section.about')!;
  it('explains how it works in three ordered steps', () => {
    const steps = [...about(renderHowPage(false)).querySelectorAll('ol.steps > li')];
    expect(steps.map(li => li.querySelector('.st-t')!.textContent)).toEqual(['Drop your file', 'Pick a format', 'Download the result']);
  });
  it('lists the four reasons, including iPhone via Safari', () => {
    const a = about(renderHowPage(false));
    expect([...a.querySelectorAll('.why .tt')].map(t => t.textContent)).toEqual(['Free', 'Private', 'Every format', 'Works everywhere']);
    expect(a.textContent).toContain('Add to Home Screen');
  });
  it('labels its headings for screen readers', () => {
    const a = about(renderHowPage(false));
    expect([...a.querySelectorAll('h2')].map(h => h.textContent)).toEqual(['How it works', 'Why Convertly', 'Free account (optional)']);
    for (const s of a.querySelectorAll('section[aria-labelledby]')) {
      expect(a.querySelector(`#${s.getAttribute('aria-labelledby')}`)).not.toBeNull();
    }
  });
  it('shows Create account only to anonymous visitors', () => {
    expect(about(renderHowPage(false)).querySelector('a[href="#/signup"]')!.textContent).toBe('Create account');
    const inside = about(renderHowPage(true));
    expect(inside.querySelector('a[href="#/signup"]')).toBeNull();
    expect(inside.querySelector('a[href="#/account"]')!.textContent).toBe('Open my account');
  });
});

describe('How it works page', () => {
  it('has its own route', () => {
    expect(parseHash('#/how')).toEqual({ name: 'how' });
    expect(hashFor({ name: 'how' })).toBe('#/how');
  });
  it('has one h1, the explainer, and a link to start converting', () => {
    const el = renderHowPage(false);
    expect(el.querySelectorAll('h1')).toHaveLength(1);
    expect(el.querySelector('h1')!.textContent).toBe('How Convertly works');
    expect(el.querySelector('section.about ol.steps')).not.toBeNull();
    expect(el.querySelector('a[href="#/signup"]')).not.toBeNull();
    expect(el.querySelector('.how-back a')!.getAttribute('href')).toBe('#/convert');
  });
  it('hides Create account when logged in', () => {
    expect(renderHowPage(true).querySelector('a[href="#/signup"]')).toBeNull();
  });
});
