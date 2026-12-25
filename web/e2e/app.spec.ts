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

test('home is the upload card; the header links go to Convert and How it works', async ({ page, isMobile }) => {
  test.skip(!!isMobile, 'the header links are hidden on phones (the footer carries them)');
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Select your file to convert' })).toBeVisible();
  await expect(page.getByRole('navigation', { name: 'Main' }).getByRole('link')).toHaveText(['Convert', 'How it works']);
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'How it works' }).click();
  await expect(page).toHaveURL(/#\/how$/);
  await expect(page.getByRole('heading', { name: 'How Convertly works' })).toBeFocused();
  await page.getByRole('link', { name: 'Convertly home' }).first().click();
  await expect(page.getByRole('heading', { name: 'Select your file to convert' })).toBeVisible();
});

test('initial load does not steal focus (first Tab reaches the brand link)', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Select your file to convert' })).toBeVisible();
  expect(await page.evaluate(() => document.activeElement === document.body)).toBe(true);
  await page.keyboard.press('Tab'); // skip link
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Convertly home' }).first()).toBeFocused();
});

test('the footer links to Terms & Conditions and Privacy Policy', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('link', { name: 'Privacy Policy' }).click();
  await expect(page.getByRole('heading', { name: 'Privacy Policy', level: 1 })).toBeFocused();
  await page.getByRole('link', { name: 'Terms & Conditions' }).click();
  await expect(page.getByRole('heading', { name: 'Terms & Conditions', level: 1 })).toBeFocused();
});

test('unknown routes and old PDF tool links show Page not found', async ({ page }) => {
  await page.goto('/#/nope');
  await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible();
  await page.goto('/#/t/merge');
  await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible();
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

test('the site starts dark even on a light device, and the toggle picks light and is remembered', async ({ page }) => {
  const bg = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  await page.emulateMedia({ colorScheme: 'light' });
  await page.goto('/#/convert');
  expect(await bg()).toBe('rgb(11, 15, 20)');
  await page.locator('#theme').click();
  await expect.poll(bg).toBe('rgb(248, 250, 252)'); // the swap runs inside a view transition, one frame later
  await page.reload();
  expect(await bg()).toBe('rgb(248, 250, 252)');
});
