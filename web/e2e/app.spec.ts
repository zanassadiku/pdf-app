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

/** A tiny uncompressed PDF with `pages` pages, built byte by byte (no PDF library needed). */
function makePdf(pages: number): Buffer {
  const objs: string[] = ['<< /Type /Catalog /Pages 2 0 R >>', '', '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'];
  const kids: string[] = [];
  for (let i = 0; i < pages; i++) {
    const text = `BT /F1 36 Tf 72 700 Td (Page ${i + 1}) Tj ET`;
    objs.push(`<< /Length ${text.length} >>\nstream\n${text}\nendstream`);
    objs.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ${objs.length} 0 R >>`);
    kids.push(`${objs.length} 0 R`);
  }
  objs[1] = `<< /Type /Pages /Kids [${kids.join(' ')}] /Count ${pages} >>`;
  let body = '%PDF-1.4\n';
  const offsets = objs.map((o, i) => { const at = body.length; body += `${i + 1} 0 obj\n${o}\nendobj\n`; return at; });
  const xref = body.length;
  body += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n${offsets.map(o => `${String(o).padStart(10, '0')} 00000 n \n`).join('')}`;
  body += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(body, 'latin1');
}
const pdfFile = (name: string, pages: number) => ({ name, mimeType: 'application/pdf', buffer: makePdf(pages) });

test('merge: add files, reorder with the keyboard-friendly buttons, run and download', async ({ page }) => {
  await page.goto('/#/t/merge');
  const run = page.getByRole('button', { name: 'Merge PDF' });
  await expect(run).toBeDisabled();
  await page.locator('#view-app input[type="file"]').setInputFiles([pdfFile('first.pdf', 2), pdfFile('second.pdf', 3)]);
  const names = page.locator('.flist .fname');
  await expect(names).toHaveText(['first.pdf', 'second.pdf']);
  await page.getByRole('button', { name: 'Move second.pdf up' }).click();
  await expect(names).toHaveText(['second.pdf', 'first.pdf']);
  await expect(page.getByRole('button', { name: 'Move second.pdf down' })).toBeFocused(); // focus follows the moved file
  await expect(run).toBeEnabled();
  await run.click();
  const link = page.getByRole('link', { name: 'Download PDF' });
  await expect(link).toBeVisible({ timeout: 90_000 });
  await expect(link).toBeFocused();
  const [download] = await Promise.all([page.waitForEvent('download'), link.click()]);
  const bytes = readFileSync((await download.path())!);
  expect(bytes.subarray(0, 5).toString()).toBe('%PDF-');
  await page.getByRole('button', { name: 'Start again' }).click();
  await expect(page.locator('.flist .fname')).toHaveCount(0);
  await expect(run).toBeDisabled();
});

test('compress: choose a level, run and download', async ({ page }) => {
  await page.goto('/#/t/compress');
  await expect(page.getByText('Compression re-encodes images')).toBeVisible();
  await page.locator('#view-app input[type="file"]').setInputFiles([pdfFile('scan.pdf', 3)]);
  await page.getByLabel('Compression').selectOption('extreme');
  await page.getByRole('button', { name: 'Compress PDF' }).click();
  const link = page.getByRole('link', { name: 'Download PDF' });
  await expect(link).toBeVisible({ timeout: 90_000 });
  // A tiny text-only PDF cannot shrink: either the before/after line or the server's "already compressed" warning shows.
  await expect(page.locator('.result .saved, .result .warn li').first()).toBeVisible();
  const [download] = await Promise.all([page.waitForEvent('download'), link.click()]);
  expect(readFileSync((await download.path())!).subarray(0, 5).toString()).toBe('%PDF-');
});

/** Page count of a PDF: the /Count of its page tree root (ours and pikepdf's outputs keep one root /Pages). */
async function pageCount(bytes: Buffer): Promise<number> {
  const counts = [...bytes.toString('latin1').matchAll(/\/Count\s+(\d+)/g)].map(m => Number(m[1]));
  return Math.max(...counts);
}

test('remove pages: pick 2 and 4 from thumbnails, run, the download has 10 of 12 pages', async ({ page }) => {
  await page.goto('/#/t/remove-pages');
  await page.locator('#view-app input[type="file"]').setInputFiles([pdfFile('twelve.pdf', 12)]);
  const grid = page.getByRole('list', { name: 'Pages' });
  await expect(grid.getByRole('button')).toHaveCount(12, { timeout: 60_000 });
  await expect(grid.getByRole('img', { name: 'Page 12' })).toHaveJSProperty('complete', true);
  await grid.getByRole('button', { name: 'Page 2' }).click();
  const four = grid.getByRole('button', { name: 'Page 4' });
  await four.focus();
  await page.keyboard.press('Space'); // keyboard toggles exactly once
  await expect(four).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByLabel('Pages to remove')).toHaveValue('2,4');
  await page.getByRole('button', { name: 'Remove pages' }).click();
  const link = page.getByRole('link', { name: 'Download PDF' });
  await expect(link).toBeVisible({ timeout: 90_000 });
  const [download] = await Promise.all([page.waitForEvent('download'), link.click()]);
  expect(await pageCount(readFileSync((await download.path())!))).toBe(10);
});

test('organize: reorder and rotate with the picker buttons, typed fields follow', async ({ page }) => {
  await page.goto('/#/t/organize');
  await page.locator('#view-app input[type="file"]').setInputFiles([pdfFile('three.pdf', 3)]);
  await expect(page.getByRole('button', { name: 'Move page 1 later' })).toBeVisible({ timeout: 60_000 });
  await page.getByRole('button', { name: 'Move page 1 later' }).click();
  await page.getByRole('button', { name: 'Rotate page 3 right' }).click();
  await page.getByRole('button', { name: 'Remove page 2' }).click();
  await expect(page.getByLabel('Page order')).toHaveValue('1,3');
  await expect(page.getByLabel('Rotations')).toHaveValue('3:90');
  await page.getByRole('button', { name: 'Organize PDF' }).click();
  const link = page.getByRole('link', { name: 'Download PDF' });
  await expect(link).toBeVisible({ timeout: 90_000 });
  const [download] = await Promise.all([page.waitForEvent('download'), link.click()]);
  const bytes = readFileSync((await download.path())!);
  expect(await pageCount(bytes)).toBe(2);
  expect(bytes.toString('latin1')).toMatch(/\/Rotate 90/);
});

// --- Task 12: the remaining PDF tool flows ---

const PNG_32 = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAAAJ0lEQVR4nO3NMQ0AAAwDoPpXVllVsWMJGCA9FoFAIBAIBAKBQPAlGGDXYIj+Um+RAAAAAElFTkSuQmCC', 'base64'); // 32x32 grey (a 1x1 PNG is rejected by the backend)
const pngFile = (name: string) => ({ name, mimeType: 'image/png', buffer: PNG_32 });
const FIXTURE_PASSWORD = 'e2e-fixture-pw'; // test fixture only

async function runAndDownload(page: import('@playwright/test').Page, runName: string) {
  await page.getByRole('button', { name: runName, exact: true }).click();
  const link = page.getByRole('link', { name: /^Download/ });
  await expect(link).toBeVisible({ timeout: 90_000 });
  const [download] = await Promise.all([page.waitForEvent('download'), link.click()]);
  return { name: download.suggestedFilename(), bytes: readFileSync((await download.path())!), path: (await download.path())! };
}

test('home grid lists every tool card plus Convert, and a card opens its page', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Organize' })).toBeVisible();
  expect(await page.locator('a.tcard').count()).toBeGreaterThanOrEqual(19); // 18 tools + Convert
  await expect(page.getByRole('link', { name: /^Convert Turn any file/ })).toBeVisible();
  await page.getByRole('link', { name: /^Split PDF/ }).click();
  await expect(page.getByRole('heading', { name: 'Split PDF' })).toBeVisible();
});

test('merge of 2 + 3 pages gives a 5-page PDF', async ({ page }) => {
  await page.goto('/#/t/merge');
  await page.locator('#view-app input[type="file"]').setInputFiles([pdfFile('a.pdf', 2), pdfFile('b.pdf', 3)]);
  const { bytes } = await runAndDownload(page, 'Merge PDF');
  expect(bytes.subarray(0, 5).toString()).toBe('%PDF-');
  expect(await pageCount(bytes)).toBe(5);
});

test('split into ranges downloads a ZIP', async ({ page }) => {
  await page.goto('/#/t/split');
  await page.locator('#view-app input[type="file"]').setInputFiles([pdfFile('six.pdf', 6)]);
  await page.getByRole('textbox', { name: /^Pages/ }).fill('1-2,3-6');
  const { name, bytes } = await runAndDownload(page, 'Split PDF');
  expect(name).toMatch(/\.zip$/);
  expect(bytes.subarray(0, 2).toString()).toBe('PK');
});

test('protect with a password, then unlock the result with it', async ({ page }) => {
  await page.goto('/#/t/protect');
  await page.locator('#view-app input[type="file"]').setInputFiles([pdfFile('plain.pdf', 2)]);
  await page.getByLabel(/^Password/).fill(FIXTURE_PASSWORD);
  const locked = await runAndDownload(page, 'Protect PDF');
  expect(locked.bytes.toString('latin1')).toContain('/Encrypt');

  await page.goto('/#/t/unlock');
  await page.locator('#view-app input[type="file"]').setInputFiles([{ name: 'locked.pdf', mimeType: 'application/pdf', buffer: locked.bytes }]);
  await page.getByLabel(/^Password/).fill(FIXTURE_PASSWORD);
  const open = await runAndDownload(page, 'Unlock PDF');
  expect(open.bytes.subarray(0, 5).toString()).toBe('%PDF-');
  expect(open.bytes.toString('latin1')).not.toContain('/Encrypt');
});

test('unlock with a wrong password shows the friendly error', async ({ page }) => {
  await page.goto('/#/t/protect');
  await page.locator('#view-app input[type="file"]').setInputFiles([pdfFile('plain.pdf', 1)]);
  await page.getByLabel(/^Password/).fill(FIXTURE_PASSWORD);
  const locked = await runAndDownload(page, 'Protect PDF');

  await page.goto('/#/t/unlock');
  await page.locator('#view-app input[type="file"]').setInputFiles([{ name: 'locked.pdf', mimeType: 'application/pdf', buffer: locked.bytes }]);
  await page.getByLabel(/^Password/).fill('definitely-not-it');
  await page.getByRole('button', { name: 'Unlock PDF', exact: true }).click();
  await expect(page.locator('.fail')).toHaveText('That password is not correct.', { timeout: 90_000 });
});

test('images to PDF: two PNGs become a two-page PDF', async ({ page }) => {
  await page.goto('/#/t/images-to-pdf');
  await page.locator('#view-app input[type="file"]').setInputFiles([pngFile('one.png'), pngFile('two.png')]);
  const { bytes } = await runAndDownload(page, 'Images to PDF');
  expect(bytes.subarray(0, 5).toString()).toBe('%PDF-');
  expect(await pageCount(bytes)).toBe(2);
});

test('keyboard: Tab reaches a card, Enter opens it, Back returns home', async ({ page, isMobile }) => {
  test.skip(!!isMobile, 'keyboard tabbing is a desktop flow');
  await page.goto('/');
  const card = page.getByRole('link', { name: /^Merge PDF/ });
  await expect(card).toBeVisible();
  for (let i = 0; i < 40 && !(await card.evaluate(el => el === document.activeElement)); i++) await page.keyboard.press('Tab');
  await expect(card).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Merge PDF' })).toBeFocused();
  await page.goBack();
  await expect(page.getByRole('heading', { name: /Every PDF tool/ })).toBeVisible();
});
