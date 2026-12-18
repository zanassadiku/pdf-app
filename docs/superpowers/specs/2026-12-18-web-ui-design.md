# Web UI — Design

Date: 2026-12-18. Builds on `2026-12-18-universal-converter-design.md` and the finished conversion engine API.

## Goal
A single-page, installable web app in which a person drops one file, picks a target format, sees warnings before converting, converts, and downloads the result. No account. Files are deleted by the server after one hour.

## Visual design
- Palette "Rose Gold", restrained and flat: paper `#FBF4F1`, ink `#3B1B2B`, berry `#8E2F5C`, rose `#D98A9A`, brass `#B9854F`, hairline `#E7D3D3`.
- Dark theme: deep berry (`#2A141F` paper, `#F3E4E4` ink, `#E39BB8` accent). Follows the device setting; a header toggle overrides it and is remembered in `localStorage`.
- Georgia-style serif for headings, system sans for UI text. Hairline rules, no gradients, glow, sparkles, emoji or bouncing/looping animation. It must not look machine-made.
- Name: plain descriptive "Convertly" (placeholder; rename by search-and-replace in `web/`).
- Mockup: the approved home screen shown in the brainstorm session.

## Screen (layout C, editorial index)
1. Header: wordmark and theme toggle.
2. Drop area: drag-and-drop, paste, or Browse (works on phones).
3. Numbered index of four categories (Documents, Images, Audio & video, Spreadsheets & data), formats in small caps, built from `GET /api/formats`.
4. After a file is added, the index filters to the targets that file can become. Choosing a target shows route warnings (from the `warnings` map already returned by `GET /api/formats`; no extra request) and only the options that apply (quality, resolution, bitrate, from `/api/formats`).
5. Convert button, then a thin progress line fed by the SSE job stream, then a result row with Download and the note that the file is deleted in one hour.
6. Footer line: converted on the server, deleted after one hour, no account.

## Motion ("rich but elegant")
CSS transitions only: index rows slide and highlight, the chosen file settles into the drop area, the progress line fills, the result fades in. All of it is disabled under `prefers-reduced-motion`.

## Architecture
Static site, no framework: HTML, CSS, TypeScript compiled to one bundle. Served by a new nginx `web` Compose service that proxies `/api/` to the API (body size, timeouts, real-IP settings from `deploy/nginx.conf`) and sets security headers (CSP, nosniff, frame denial).

Files under `web/`:
- `index.html`, `styles.css` (tokens, dark variant, layout)
- `src/api.ts` — only network code: formats, upload, job status/SSE, download
- `src/state.ts` — state machine: `idle → fileChosen → targetChosen → uploading → converting → done | failed`
- `src/ui.ts` — renders state to the DOM, no network code
- `src/motion.ts` — animations
- `manifest.webmanifest`, `sw.js` — installable; the service worker caches the app shell only, never `/api/` or files

## Data flow
Load → fetch `/api/formats` once → file added: read extension, filter index, read warnings from the `/api/formats` response (no extra request) → Convert: upload, open the event stream, show download on completion. If the stream drops, poll job status instead.

## Errors
Plain messages, never raw error text: unsupported type (list what is supported), file over the limit for its format (caught before upload, using `max_mb` from `GET /api/formats`), rate limit / 503 / network loss (message plus Retry), failed job (the API's friendly message plus "Try another format").

## Accessibility
Full keyboard use; drop area is a real button; progress announced to screen readers; WCAG AA contrast in both themes; phone layout tested.

## Testing
Vitest unit tests for the state machine and API client. One Playwright end-to-end test against the real Docker stack: upload, convert, download, at desktop and phone widths.

## Out of scope for v1
Multi-file batch, multiple languages, native wrappers (separate later plan).
