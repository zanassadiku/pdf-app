import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';

test.beforeEach(async ({ page }) => {
  const problems: string[] = [];
  page.on('pageerror', e => problems.push(`pageerror: ${e.message}`));
  page.on('console', m => { if (m.type() === 'error') problems.push(`console: ${m.text()}`); }); // includes CSP violations
  (page as unknown as { problems: string[] }).problems = problems;
});
test.afterEach(async ({ page }) => {
  expect((page as unknown as { problems: string[] }).problems).toEqual([]);
});

test('home shows the four editorial index rows', async ({ page }) => {
  await page.goto('/#/convert');
  for (const name of ['Documents', 'Images', 'Audio & video', 'Spreadsheets & data']) {
    await expect(page.getByRole('heading', { name })).toBeVisible();
  }
});

test('home shows the tool grid and navigates by link', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Organize' })).toBeVisible();
  await expect(page.getByRole('link', { name: /^Convert Turn any file/ })).toHaveAttribute('href', '#/convert');
  await page.getByRole('link', { name: /^Merge PDF/ }).click();
  await expect(page).toHaveURL(/#\/t\/merge$/);
  await expect(page.getByRole('heading', { name: 'Merge PDF' })).toBeVisible();
  await page.getByRole('link', { name: 'Convertly home' }).click();
  await expect(page.getByRole('heading', { name: 'Organize' })).toBeVisible();
});

test('keyboard navigation keeps focus in the page, not on body', async ({ page }) => {
  await page.goto('/');
  const link = page.getByRole('link', { name: /^Merge PDF/ });
  await expect(link).toBeVisible();
  await link.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Merge PDF' })).toBeFocused();
  await page.getByRole('link', { name: 'Back to all tools' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: /Every PDF tool/ })).toBeFocused();
  await page.getByRole('link', { name: /^Convert Turn any file/ }).focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: /Any file/ })).toBeFocused();
});

test('initial load does not steal focus (first Tab reaches the brand link)', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Organize' })).toBeVisible();
  expect(await page.evaluate(() => document.activeElement === document.body)).toBe(true);
  await page.keyboard.press('Tab'); // skip link
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Convertly home' })).toBeFocused();
});

test('moving between two tool routes moves focus to the new heading', async ({ page }) => {
  await page.goto('/#/t/merge');
  await expect(page.getByRole('heading', { name: 'Merge PDF' })).toBeVisible();
  await page.evaluate(() => { location.hash = '#/t/split'; });
  await expect(page.getByRole('heading', { name: 'Split PDF' })).toBeFocused();
});

test('unknown routes and tools show an in-app message', async ({ page }) => {
  await page.goto('/#/nope');
  await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible();
  await page.goto('/#/t/does-not-exist');
  await expect(page.getByRole('heading', { name: 'Tool not found' })).toBeVisible();
});

test('converts Markdown to DOCX and downloads it', async ({ page }) => {
  await page.goto('/#/convert');
  await expect(page.getByRole('heading', { name: 'Documents' })).toBeVisible(); // formats loaded
  await page.locator('#file').setInputFiles({ name: 'notes.md', mimeType: 'text/markdown', buffer: Buffer.from('# Hello\n\nSome *text*.\n') });
  await expect(page.locator('#drop-title')).toHaveText('notes.md');
  await page.getByRole('button', { name: 'DOCX', exact: true }).click();
  await page.getByRole('button', { name: 'Convert to DOCX' }).click();
  const link = page.getByRole('link', { name: 'Download DOCX' });
  await expect(link).toBeVisible({ timeout: 90_000 });
  const [download] = await Promise.all([page.waitForEvent('download'), link.click()]);
  expect(download.suggestedFilename()).toBe('notes.docx');
  expect(readFileSync((await download.path())!).subarray(0, 2).toString()).toBe('PK'); // a real zip-based docx
});

test('rejects an unsupported file with a plain message', async ({ page }) => {
  await page.goto('/#/convert');
  await expect(page.getByRole('heading', { name: 'Documents' })).toBeVisible();
  await page.locator('#file').setInputFiles({ name: 'mystery.xyz', mimeType: 'application/octet-stream', buffer: Buffer.from('hi') });
  await expect(page.locator('#drop-error')).toContainText("can't convert this file type");
});

test('no horizontal scrolling, before and after choosing a file', async ({ page }) => {
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  await page.goto('/#/convert');
  await expect(page.getByRole('heading', { name: 'Documents' })).toBeVisible();
  expect(await overflow()).toBeLessThanOrEqual(0);
  await page.locator('#file').setInputFiles({ name: 'a-very-long-file-name-that-keeps-going-and-going-and-going.md', mimeType: 'text/markdown', buffer: Buffer.from('# x\n') });
  await expect(page.getByRole('button', { name: 'DOCX', exact: true })).toBeVisible();
  expect(await overflow()).toBeLessThanOrEqual(0);
});

test('dark mode follows the device, and the toggle overrides and is remembered', async ({ page }) => {
  const bg = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.goto('/#/convert');
  expect(await bg()).toBe('rgb(42, 20, 31)');
  await page.locator('#theme').click();
  await expect.poll(bg).toBe('rgb(251, 244, 241)'); // the swap runs inside a view transition, one frame later
  await page.reload();
  expect(await bg()).toBe('rgb(251, 244, 241)');
});
