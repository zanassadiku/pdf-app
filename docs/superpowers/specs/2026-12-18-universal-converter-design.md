# Universal File Converter — Design Spec

Date: 2026-12-18
Status: Approved (design), pending spec review

## 1. Goal

A free, beautiful app that converts files between many formats (not just PDF) while preserving quality and data. It runs on desktop, mobile, Linux and Mac, and is delivered with Docker.

## 2. Decisions

| Topic | Decision |
|---|---|
| Platforms | One web UI (installable PWA) served by a Dockerised backend. Works on Windows, Mac, Linux, Android, iOS. Native wrappers (Tauri desktop, Capacitor mobile) are a later sub-project. |
| Accounts | None. Anyone can use it. |
| File privacy | Uploads and results are deleted automatically after 1 hour. |
| Hosting | Self-hosted via `docker compose up` (own machine or VPS). |
| Cost | Free to use. |

## 3. Scope

### Sub-projects (each gets its own plan and build cycle)

1. **Conversion engine + API + Docker** (first)
2. **Web UI / PWA**
3. **Native packaging** (later, out of scope here)

### Version 1 format categories

- **Documents:** PDF, DOCX, ODT, TXT, HTML, Markdown, EPUB
- **Images:** PNG, JPG, WebP, HEIC, SVG, TIFF, GIF, and to/from PDF
- **Audio/Video:** MP3, WAV, FLAC, MP4, MKV, MOV, GIF
- **Spreadsheets/Data:** XLSX, CSV, ODS, JSON, XML

Further formats are added later by registering new converters.

## 4. Architecture

Services, run by Docker Compose:

- `web` — nginx serving the built PWA and proxying `/api`.
- `api` — FastAPI (Python). Accepts uploads, validates, enqueues jobs, reports status, serves downloads.
- `worker` — Python worker with all converter tools installed. Consumes jobs from the queue.
- `redis` — job queue and job state.
- Cleanup task — deletes files and job records older than 1 hour.

### Converter tools

| Category | Tools |
|---|---|
| Documents | LibreOffice (headless), Pandoc, PDF tooling (poppler, pikepdf/ocrmypdf where useful) |
| Images | libvips / ImageMagick, `pillow-heif` for HEIC, Inkscape or librsvg for SVG |
| Audio/Video | FFmpeg |
| Data | pandas, openpyxl, lxml, LibreOffice for ODS |

### Conversion routing

A registry maps `(input_format, output_format)` to a converter. Where no direct converter exists, the router may chain through an intermediate format (for example DOCX to PDF to PNG). The API exposes the available targets for a given input, and the UI only shows conversions that exist.

### API (sketch)

- `POST /api/jobs` — upload file + target format + options; returns `job_id`.
- `GET /api/jobs/{id}` — status and progress.
- `GET /api/jobs/{id}/events` — live progress (SSE).
- `GET /api/jobs/{id}/download` — result file.
- `GET /api/formats` — supported inputs and the targets available for each.

## 5. Fidelity rules

- Lossless output is the default where the target format allows it (PNG, FLAC, WAV, ODF).
- Quality options appear only for lossy targets (JPG, WebP, MP3, MP4).
- Metadata (EXIF, ID3, document properties) is preserved when the target supports it.
- When a conversion would lose information (for example transparency to JPG, or layout to plain text), the job response includes a warning, and the UI shows it before the user confirms.

## 6. UI

- Soft, girly palette: pink, lilac, peach, cream. Rounded, glassy cards. Light and dark themes.
- Drag-and-drop zone with floating and sparkle animation, smooth transitions (Framer Motion).
- Progress rings with live status, and a confetti burst on completion.
- Responsive layout for phones, tablets and desktops. Installable as a PWA with offline shell.
- Stack: React + Vite + TypeScript.

## 7. Security and limits

- Maximum upload size and per-file timeout, configurable by environment variables.
- File type detected by content (magic bytes), not by extension alone.
- Workers run as a non-root user with CPU and memory limits and no outbound network access.
- Rate limiting per IP on the free public service.
- Uploaded names are sanitised, and files are stored under random IDs.

## 8. Error handling

- Unsupported or corrupt input returns a clear message, and the job is marked failed.
- Worker crash or timeout marks the job failed, and the temporary files are cleaned up.
- The UI shows a friendly error with a retry action.

## 9. Testing

- Golden-file tests per converter, including round-trip checks for lossless pairs.
- API tests for upload, status, download, limits and expiry.
- Playwright smoke test of the UI covering upload, convert and download.
- The CI builds and runs the Docker images.

## 10. Out of scope for now

Accounts and history, native desktop and mobile packaging, OCR as a headline feature, batch and zip uploads, and a plugin system.
