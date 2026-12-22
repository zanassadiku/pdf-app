import { describe, expect, it } from 'vitest';
import { quotaNote, type Quota } from './quota';

const flush = () => new Promise(r => setTimeout(r, 0));
const note = async (q: Quota | Error) => {
  const el = quotaNote(() => (q instanceof Error ? Promise.reject(q) : Promise.resolve(q)));
  await flush();
  return el;
};

describe('free conversions note', () => {
  it('tells guests how many are left, with a login link', async () => {
    const el = await note({ limit: 5, used: 2, remaining: 3 });
    expect(el.hidden).toBe(false);
    expect(el.textContent).toBe('3 of 5 free conversions left today. Log in for unlimited');
    expect(el.querySelector('a')!.getAttribute('href')).toBe('#/login');
  });
  it('says so when today’s are used up', async () => {
    const el = await note({ limit: 5, used: 5, remaining: 0 });
    expect(el.textContent).toContain("You've used today's 5 free conversions.");
    expect(el.classList.contains('out')).toBe(true);
  });
  it('is hidden for logged-in users and on failure', async () => {
    expect((await note({ limit: null, used: 0, remaining: null })).hidden).toBe(true);
    expect((await note(new Error('down'))).hidden).toBe(true);
  });
});
