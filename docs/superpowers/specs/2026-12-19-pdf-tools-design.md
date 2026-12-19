# PDF Tools (iLovePDF-style) — Design

Status: implemented (branch `feat/conversion-engine`). Builds on `2026-12-18-universal-converter-design.md` (engine) and `2026-12-18-web-ui-design.md` (web UI).

## Goal

Add the everyday PDF utilities people know from iLovePDF to Convertly, free and self-hosted, with the same privacy model (no accounts, files deleted after 1 hour). The existing format converter stays as the "Convert" tool.

## Tools in v1 (all four groups the user chose)

| Group | Tool id | Inputs | Output | Engine |
|---|---|---|---|---|
| Organize | `merge` | 2–20 PDFs, user-ordered | 1 PDF | pikepdf (qpdf) |
| | `split` | 1 PDF; ranges (`1-3,5,8-`) or "every N pages" | 1 PDF if one file results, otherwise ZIP of PDFs (real extension recorded in the job `dst_fmt`) | pikepdf |
| | `remove-pages` | 1 PDF; page list | PDF | pikepdf |
| | `extract-pages` | 1 PDF; page list | PDF | pikepdf |
| | `organize` | 1 PDF; page order + per-page rotation | PDF | pikepdf |
| | `rotate` | 1 PDF; 90/180/270, all or ranges | PDF | pikepdf |
| Optimize | `compress` | 1 PDF; level low/recommended/extreme | PDF | Ghostscript |
| | `repair` | 1 damaged PDF | PDF | pikepdf recovery (bundled libqpdf), then Ghostscript fallback |
| | `ocr` | 1 scanned PDF or image; language(s) | searchable PDF | OCRmyPDF + Tesseract |
| Edit & secure | `page-numbers` | 1 PDF; position, start number, format | PDF | pikepdf + reportlab overlay |
| | `watermark` | 1 PDF; text only (image watermark dropped in v1), opacity, rotation, position | PDF | reportlab overlay + pikepdf |
| | `crop` | 1 PDF; margins in mm or % | PDF | pikepdf (CropBox) |
| | `protect` | 1 PDF; password | PDF (AES-256) | pikepdf |
| | `unlock` | 1 PDF; password (required if user-password protected) | PDF | pikepdf |
| Convert extras | `images-to-pdf` | 1–50 images, ordered; page size (fit / A4 / Letter), margin | 1 PDF | img2pdf (already installed) |
| | `pdf-to-images` | 1 PDF; png/jpg, DPI 72–300 | ZIP of images | poppler `pdftoppm` (already installed) |
| | `html-to-pdf` | 1 HTML file (no network) | PDF | LibreOffice (already installed) |
| | `pdf-to-pdfa` | 1 PDF | PDF/A-2b | Ghostscript |

Out of v1: edit-text-in-PDF, sign, redact, compare, translate, AI summarise (each needs an editor UI or an external service; separate plans).

"Lossless" rules: organize/rotate/crop/protect/unlock/merge/split never re-encode page content. Compress and PDF/A are the only lossy or rewriting tools and say so on their pages.

## Architecture

Reuse the whole job system (Redis job store, RQ worker, SSE events, download, 1 h cleanup, rate limit, size caps, nginx).

- New module `backend/app/pdftools/` with one file per group (`organize.py`, `optimize.py`, `secure.py`, `extras.py`) and `registry.py`-style table: `TOOLS[tool_id] = ToolSpec(inputs, min_files, max_files, options_schema, run)`.
- New endpoints:
  - `GET /api/tools` → list of tools with id, group, title, accepted input formats, file count limits, option schema (the UI renders option forms from this, same pattern as `/api/formats`).
  - `POST /api/tools/{tool_id}` multipart: `files` (repeated, order preserved), `options` (JSON string, validated per tool). Returns 202 `{job_id}` like `/api/jobs`.
- Job record gains `kind: "tool"`, `tool_id`, and a list of input files (`in-0.pdf`, `in-1.pdf`…). The worker's task dispatches on `kind`. Status, SSE, download endpoints are unchanged; multi-output tools return a ZIP (`download` sets filename and content type accordingly).
- Validation reuses the engine's content sniffing: every uploaded file's magic bytes must match its claimed type (PDF header, image signatures). Page-range and option parsing is strict with friendly `{detail}` errors.
- Passwords are passed in the `options` field, held only in the job record in Redis until the job ends, never logged, and removed from the record when the job completes (same TTL rules as the files).
- Docker image adds: `qpdf`, `ghostscript`, `ocrmypdf`, `tesseract-ocr` (+ `eng` and a few common language packs; list configurable), pip: `pikepdf`, `reportlab`. Image grows by roughly 300–400 MB; stated in README.

## Safety

- Ghostscript runs with `-dSAFER`; tesseract/ocrmypdf run with job time budget (existing `job_budget`), no network. LibreOffice for HTML is run with network access blocked by the container's network (backend network is internal already) and external resources disabled.
- Decompression/page-count limits: max 2000 pages per PDF for rendering tools (`pdf-to-images`, `ocr`), max rendered pixels per page, same upload size caps as today (configurable via env).
- Output of ZIP tools is capped; ZIP entries use generated names only (no user-controlled paths).

## Web UI

- New home view: a grid of tool cards grouped by the four categories, plus the current converter as the first card, "Convert". Same glass-and-glow look as the redesign in progress.
- Hash routes (`#/merge`, `#/compress`, …) so the PWA and refresh work with no server routing change. Home = `#/`.
- One generic tool page driven by `/api/tools` metadata: multi-file drop zone with drag-to-reorder thumbnails/filenames (for merge/images), the option form for the tool, the Convert-style progress scene, then download. Page-level specials: page thumbnails with click-to-select/rotate for `organize`, `remove-pages`, `extract-pages` (rendered client-side from a server preview endpoint `POST /api/tools/preview` returning page PNG thumbnails, or by pdf.js if added; decision: server thumbnails via poppler, no new JS dependency).
- Everything keeps the existing security rules (no innerHTML, no inline styles, strict CSP) and accessibility (keyboard reorder, aria-live status).

## Testing

- Backend unit tests per tool on generated sample PDFs (pikepdf-built) checking page count, rotation, text preserved, encryption flags, PDF/A metadata; negative tests for bad ranges, wrong password, non-PDF bytes, oversized input.
- API tests for `/api/tools` and `POST /api/tools/{id}` (limits, validation, multi-file order, ZIP output).
- Web unit tests for routing, option-form rendering, reorder logic; Playwright e2e for merge, split, compress, protect → unlock round trip.
- The full backend suite continues to run in Docker.

## Delivery plan

A separate implementation plan, `docs/superpowers/plans/2026-12-19-pdf-tools.md`, covers backend tools first, then web. It also carries rulings that amend this spec: OCR page cap 300, thumbnails as a hidden `thumbnails` tool job, and no duplicate pages in `organize`. It is executed with the same subagent-driven process, on the existing branch `feat/conversion-engine` after the glass-and-glow redesign has landed.

## Decisions I made (change any)

1. LibreOffice for HTML→PDF instead of WeasyPrint (already installed, no new dependency).
2. Server-side page thumbnails instead of adding pdf.js.
3. Hash routing, no framework.
4. Edit-in-place PDF editing, signing, redaction, comparison and AI tools are out of v1.

## Implementation rulings

Decisions made while implementing, which supersede the text above where they differ:

- `split` returns one PDF when a single file results, otherwise a ZIP.
- `watermark` is text-only; image watermarks are not in v1.
- `repair` tries pikepdf first and falls back to Ghostscript.
- `ocr` is capped at 300 pages.
- Page thumbnails come from a hidden `thumbnails` tool job (not listed as a card), served at `/api/jobs/<id>/pages/<n>`; it renders with `-scale-to-x 260 -scale-to-y -1`, and the pages endpoint caps `n` at 200 (422 above).
- `organize` allows no duplicate pages.
