import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { renderLegalPage } from './legal';
import { hashFor, parseHash } from './router';

describe('legal routes', () => {
  it.each([['#/terms', 'terms'], ['#/privacy', 'privacy']] as const)('%s is its own page', (hash, name) => {
    expect(parseHash(hash)).toEqual({ name });
    expect(hashFor({ name })).toBe(hash);
  });
});

describe('legal pages', () => {
  it.each([['terms', 'Terms & Conditions'], ['privacy', 'Privacy Policy']] as const)('%s: one h1, no date, a back link, labelled sections', (page, title) => {
    const el = renderLegalPage(page);
    expect([...el.querySelectorAll('h1')].map(x => x.textContent)).toEqual([title]);
    expect(el.textContent).not.toContain('Last updated');
    expect(el.querySelector('a.back')).not.toBeNull();
    const sections = [...el.querySelectorAll<HTMLElement>('section.legal-s')];
    expect(sections.length).toBeGreaterThan(4);
    for (const s of sections) expect(s.querySelector(`#${s.getAttribute('aria-labelledby')}`)?.tagName).toBe('H2');
  });

  it('the privacy policy states the real retention times', () => {
    const text = renderLegalPage('privacy').textContent!;
    expect(text).toContain('deleted automatically within 1 hour.');
    expect(text).not.toContain('24 hours');
    expect(text).toContain('up to 30 days');
    expect(text).toContain('a link that works for 30 minutes and can be used once');
    expect(text).toContain('removed after 30 days');
    expect(text).toContain('within a few minutes');
    expect(text).toContain('delete your account');
  });

  it('the terms say there is no daily limit and mention account deletion', () => {
    const text = renderLegalPage('terms').textContent!;
    expect(text).toContain('no daily limit');
    expect(text).toContain('up to 200 MB');
    expect(text).toContain('the same for everyone');
    expect(text).toContain('It only adds a history');
    expect(text).toContain('delete your account at any time');
  });
});

describe('footer', () => {
  const doc = new DOMParser().parseFromString(readFileSync('public/index.html', 'utf8'), 'text/html');
  it('links to Terms & Conditions and Privacy Policy', () => {
    const links = [...doc.querySelectorAll<HTMLAnchorElement>('.foot-base a')].map(a => [a.textContent, a.getAttribute('href')]);
    expect(links).toEqual([['Terms & Conditions', '#/terms'], ['Privacy Policy', '#/privacy']]);
  });
});
