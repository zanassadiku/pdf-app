import { readFileSync } from 'node:fs';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { sample } from './fixtures';
import { initialState } from './state';
import type { State } from './state';
import { createView } from './ui';
import type { Handlers } from './ui';

const handlers = (): Handlers => ({
  onTarget: vi.fn(), onOption: vi.fn(), onConvert: vi.fn(), onBack: vi.fn(), onRetry: vi.fn(), onReset: vi.fn(), onReload: vi.fn(),
});
const st = (p: Partial<State>): State => ({ ...initialState(), data: sample, ...p });
const $ = (sel: string) => document.querySelector(sel) as HTMLElement;

beforeEach(() => {
  const html = readFileSync('public/index.html', 'utf8');
  document.body.innerHTML = /<body>([\s\S]*)<\/body>/.exec(html)![1]!.replace(/<script[\s\S]*?<\/script>/g, '');
});

describe('createView', () => {
  it('idle: shows all four index rows, formats are not clickable', () => {
    createView(document, handlers()).render(st({ phase: 'idle' }));
    expect($('#index').hidden).toBe(false);
    expect(document.querySelectorAll('#index .row')).toHaveLength(4);
    expect(document.querySelectorAll('#index button')).toHaveLength(0);
    expect($('#panel').hidden).toBe(true);
    expect($('#drop-title').textContent).toBe('Drop a file here');
  });

  it('shows a rejected-file message under the drop area', () => {
    createView(document, handlers()).render(st({ phase: 'idle', error: 'Unsupported.' }));
    expect($('#drop-error').textContent).toBe('Unsupported.');
  });

  it('chosen: file name is text only, index filters to targets as buttons', () => {
    const file = new File(['x'], '<img src=x onerror=alert(1)>.pdf');
    const view = createView(document, handlers());
    view.render(st({ phase: 'chosen', file, source: 'pdf' }));
    expect($('#drop-title').textContent).toBe('<img src=x onerror=alert(1)>.pdf');
    expect(document.querySelector('#drop img')).toBeNull();
    expect([...document.querySelectorAll('#index button')].map(b => b.textContent)).toEqual(['DOCX', 'PNG']);
  });

  it('clicking a target calls the handler', () => {
    const on = handlers();
    createView(document, on).render(st({ phase: 'chosen', file: new File(['x'], 'a.pdf'), source: 'pdf' }));
    ($('#index button[data-format="docx"]')).click();
    expect(on.onTarget).toHaveBeenCalledWith('docx');
  });

  it('ready: marks the target, lists warnings and options, offers Convert', () => {
    const on = handlers();
    createView(document, on).render(
      st({ phase: 'ready', file: new File(['x'], 'a.png'), source: 'png', target: 'jpg', warnings: ['JPG is lossy.'] }),
    );
    expect($('#index button[data-format="jpg"]').getAttribute('aria-pressed')).toBe('true');
    expect($('#panel .warn li').textContent).toBe('JPG is lossy.');
    expect(document.querySelectorAll('#panel .opt')).toHaveLength(1); // quality
    const q = $('#panel input[type="number"]') as HTMLInputElement;
    q.value = '80';
    q.dispatchEvent(new Event('input'));
    expect(on.onOption).toHaveBeenCalledWith('quality', 80);
    q.value = '';
    q.dispatchEvent(new Event('input'));
    expect(on.onOption).toHaveBeenLastCalledWith('quality', undefined);
    const convert = [...document.querySelectorAll('#panel button')].find(b => b.textContent === 'Convert to JPG') as HTMLElement;
    convert.click();
    expect(on.onConvert).toHaveBeenCalled();
  });

  it('uploading and converting: progress bar updates in place without re-rendering', () => {
    const view = createView(document, handlers());
    const base = st({ phase: 'converting', file: new File(['x'], 'a.png'), source: 'png', target: 'jpg' });
    view.render({ ...base, progress: 10 });
    const bar = $('#panel .bar');
    expect(bar.getAttribute('role')).toBe('progressbar');
    expect(bar.getAttribute('aria-valuenow')).toBe('10');
    view.render({ ...base, progress: 55 }, { ...base, progress: 10 });
    expect($('#panel .bar')).toBe(bar);
    expect(bar.getAttribute('aria-valuenow')).toBe('55');
    expect(($('#panel .fill')).style.getPropertyValue('--p')).toBe('0.55');
    expect($('#index').hidden).toBe(true);
  });

  it('converting: the scene shows source and target tiles, decorative only, and the percentage follows progress', () => {
    const view = createView(document, handlers());
    const base = st({ phase: 'converting', file: new File(['x'], 'a.png'), source: 'png', target: 'jpg' });
    view.render({ ...base, progress: 0 });
    expect($('#panel .tile.from').textContent).toBe('PNG');
    expect($('#panel .tile.to').textContent).toBe('JPG');
    expect($('#panel .tile.from').getAttribute('aria-hidden')).toBe('true');
    expect($('#panel .scene').classList.contains('indet')).toBe(true);
    view.render({ ...base, progress: 40 }, { ...base, progress: 0 });
    expect($('#panel .scene').classList.contains('indet')).toBe(false);
    expect($('#panel .pct').textContent).toBe('40%');
    expect($('#panel .scene').style.getPropertyValue('--p')).toBe('0.4');
  });

  it('done: the celebration is decorative and built without style attributes', () => {
    createView(document, handlers()).render(
      st({ phase: 'done', file: new File(['x'], 'a.png'), source: 'png', target: 'jpg', downloadUrl: '/d' }),
    );
    const burst = $('#panel .burst');
    expect(burst.closest('[aria-hidden="true"]')).not.toBeNull();
    expect(burst.querySelectorAll('i').length).toBeGreaterThan(8);
    expect(burst.querySelector('i')!.style.getPropertyValue('--a')).toMatch(/deg$/);
  });

  it('drop area shows the chosen extension in its decorative icon', () => {
    const view = createView(document, handlers());
    view.render(st({ phase: 'chosen', file: new File(['x'], 'a.pdf'), source: 'pdf' }));
    expect($('#drop-ico').dataset.ext).toBe('PDF');
    expect($('#drop').classList.contains('has-file')).toBe(true);
    view.render(st({ phase: 'idle' }));
    expect($('#drop-ico').dataset.ext).toBeUndefined();
  });

  it('done: download link with the output file name, and a reset button', () => {
    const on = handlers();
    createView(document, on).render(
      st({ phase: 'done', file: new File(['x'], 'photo.final.png'), source: 'png', target: 'jpg', downloadUrl: '/api/jobs/j/download' }),
    );
    const link = $('#panel a.btn') as HTMLAnchorElement;
    expect(link.getAttribute('href')).toBe('/api/jobs/j/download');
    expect(link.hasAttribute('download')).toBe(true);
    expect(link.textContent).toBe('Download JPG');
    expect($('#panel').textContent).toContain('photo.final.jpg');
    expect($('#panel').textContent).toMatch(/deleted from the server in one hour/i);
    ([...document.querySelectorAll('#panel button')].find(b => /another file/i.test(b.textContent!)) as HTMLElement).click();
    expect(on.onReset).toHaveBeenCalled();
  });

  it('failed: shows the error with Retry and Try another format', () => {
    const on = handlers();
    createView(document, on).render(
      st({ phase: 'failed', file: new File(['x'], 'a.png'), source: 'png', target: 'jpg', error: 'Could not convert.' }),
    );
    expect($('#panel .fail').textContent).toBe('Could not convert.');
    const labels = [...document.querySelectorAll('#panel button')].map(b => b.textContent);
    expect(labels).toEqual(['Retry', 'Try another format']);
    ([...document.querySelectorAll('#panel button')][0] as HTMLElement).click();
    expect(on.onRetry).toHaveBeenCalled();
  });

  it('loadFailed: shows the message and a reload button, hides the index', () => {
    const on = handlers();
    createView(document, on).render(st({ phase: 'loadFailed', data: undefined, error: "Can't reach the server." }));
    expect($('#index').hidden).toBe(true);
    expect($('#panel').textContent).toContain("Can't reach the server.");
    ($('#panel button')).click();
    expect(on.onReload).toHaveBeenCalled();
  });

  it('announces phase changes in the status region', () => {
    const view = createView(document, handlers());
    const base = st({ phase: 'done', file: new File(['x'], 'a.png'), source: 'png', target: 'jpg', downloadUrl: '/d' });
    view.render(base, st({ phase: 'converting' }));
    expect($('#status').textContent).toMatch(/finished/i);
  });

  it('keeps focus on the clicked chip and does not re-create rows when only the target changes', () => {
    const view = createView(document, handlers());
    const file = new File(['x'], 'a.png');
    const chosen = st({ phase: 'chosen', file, source: 'png' });
    view.render(chosen);
    const rows = [...document.querySelectorAll('#index .row')];
    const chip = $('#index button[data-format="jpg"]');
    chip.focus();
    view.render({ ...chosen, phase: 'ready', target: 'jpg' }, chosen);
    expect(document.activeElement).toBe(chip);
    expect($('#index button[data-format="jpg"]')).toBe(chip);
    expect(chip.getAttribute('aria-pressed')).toBe('true');
    expect([...document.querySelectorAll('#index .row')]).toEqual(rows);
    const other = $('#index button:not([data-format="jpg"])');
    view.render({ ...chosen, phase: 'ready', target: other.dataset.format }, chosen);
    expect(chip.getAttribute('aria-pressed')).toBe('false');
    expect(other.getAttribute('aria-pressed')).toBe('true');
  });

  it('moves focus into the panel when a phase change removes the focused button', () => {
    const view = createView(document, handlers());
    const ready = st({ phase: 'ready', file: new File(['x'], 'a.png'), source: 'png', target: 'jpg' });
    view.render(ready);
    const convert = $('#panel button.btn');
    convert.focus();
    view.render({ ...ready, phase: 'uploading' }, ready);
    expect(document.body.contains(convert)).toBe(false);
    expect(document.activeElement).not.toBe(document.body);
    expect($('#panel').contains(document.activeElement)).toBe(true);
    const failed = { ...ready, phase: 'failed' as const, error: 'Could not convert.' };
    view.render(failed, ready);
    $('#panel button').focus();
    view.render({ ...failed, phase: 'ready', error: undefined }, failed);
    expect($('#panel').contains(document.activeElement)).toBe(true);
  });

  it('announces a load failure and a job failure once, via the status region only', () => {
    const view = createView(document, handlers());
    view.render(st({ phase: 'loadFailed', data: undefined, error: "Can't reach the server." }), st({ phase: 'loading' }));
    expect($('#status').textContent).toBe("Can't reach the server.");
    expect($('#panel .fail').getAttribute('role')).toBeNull();
    const file = new File(['x'], 'a.png');
    const ready = st({ phase: 'ready', file, source: 'png', target: 'jpg' });
    view.render(st({ phase: 'failed', file, source: 'png', target: 'jpg', error: 'Could not convert.' }), ready);
    expect($('#status').textContent).toBe('Could not convert.');
    expect($('#panel .fail').getAttribute('role')).toBeNull();
  });

  it('the theme button has no aria-label that would override its visible text', () => {
    expect($('#theme').hasAttribute('aria-label')).toBe(false);
  });
});
