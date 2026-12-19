import { h } from './dom';

/** Shared by the converter and the PDF tools: the progress scene and the success seal. */

const bar = (label: string) =>
  h('div', { class: 'bar', role: 'progressbar', 'aria-label': label, 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': '0' },
    h('span', { class: 'fill' }),
    h('span', { class: 'stream', 'aria-hidden': 'true' }, h('i'), h('i'), h('i')));

const tile = (cls: string, text: string) =>
  h('span', { class: `tile ${cls}`, 'aria-hidden': 'true' }, h('span', { class: 'lq' }), h('b', {}, text));

/** The conversion scene: the source tile drains into the target tile along the real progress line (see motion.setProgress). */
export function scene(from: string, to: string, state: string, label: string, note: string): HTMLElement {
  return h('div', { class: 'conv' },
    h('div', { class: 'scene' }, tile('from', from), bar(label), tile('to', to)),
    h('div', { class: 'meta' }, h('p', { class: 'state' }, state), h('span', { class: 'pct', 'aria-hidden': 'true' }, '0%')),
    h('p', { class: 'note' }, note));
}

/** A one-off burst of petals behind the success seal; decorative, removed from the a11y tree. */
function burst(): Node {
  const petals = Array.from({ length: 18 }, (_, i) => {
    const p = h('i');
    p.style.setProperty('--a', `${i * 20 + (i % 3) * 7}deg`);
    p.style.setProperty('--d', `${78 + ((i * 37) % 5) * 18}px`);
    p.style.setProperty('--r', `${(i * 53) % 180}deg`);
    p.style.setProperty('--t', `${(i % 4) * 40}ms`);
    return p;
  });
  return h('span', { class: 'burst', 'aria-hidden': 'true' }, ...petals);
}

/** The success seal: a check that pops with a ripple and a burst of petals. */
export const seal = (): HTMLElement =>
  h('div', { class: 'seal', 'aria-hidden': 'true' }, burst(), h('span', { class: 'halo' }), h('span', { class: 'check' }));

/** "PDF → ZIP" chips under the success title; decorative. */
export const route = (from: string, to: string): HTMLElement =>
  h('p', { class: 'route', 'aria-hidden': 'true' }, h('span', {}, from), h('span', { class: 'arrow' }), h('span', {}, to));
