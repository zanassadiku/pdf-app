# Universal File Converter

Free converter for documents, images, audio/video and spreadsheets. Files are deleted automatically after 1 hour. No accounts.

## Run it

    docker compose up --build

Open http://localhost:8080 for the web app. It is the only published port (bound to localhost); the API sits behind it at `/api/`.

## Try the API

    curl -F file=@notes.md -F target=docx http://localhost:8080/api/jobs
    curl http://localhost:8080/api/jobs/<job_id>
    curl -OJ http://localhost:8080/api/jobs/<job_id>/download

## Web app

Plain TypeScript bundled by esbuild; no framework. In `web/`: `npm ci && npm test` runs the unit tests; `npm run e2e` runs the Playwright tests and needs the stack running.

## Test it

    docker compose --profile test run --rm tests

The suite needs the real tools (LibreOffice, pandoc, ffmpeg, poppler, librsvg), so run it in Docker; it should finish with no skips.

## Hardening in the Compose stack

- `redis` is only on the internal `backend` network (not published to the host).
- `worker` and `cleanup` are on the `internal: true` network: no outbound internet. The worker runs as uid 10001, with a read-only root filesystem, `cap_drop: ALL`, `no-new-privileges`, 2 GB / 2 CPU limits (one job peaks around 600-800 MB) and tmpfs for `/tmp` and `$HOME` (LibreOffice profile, scratch files).
- `api` is not published to the host; it is reachable only through the `web` nginx service (`127.0.0.1:8080`). Redis is bounded (`--maxmemory 256mb`, `noeviction`) and healthchecked; api/worker wait for a healthy redis.
- Untrusted documents: LibreOffice runs with a fresh profile that disables macros and blocks externally linked images. Pandoc runs with `--sandbox` for every target other than docx/odt/epub. For docx/odt/epub targets Debian's pandoc cannot run its writers sandboxed, so only stage 1 (parsing the upload to a JSON AST) is sandboxed; the AST is then stripped of images, raw nodes and all metadata except title/author/date/lang before an unsandboxed stage 2 writes the file.
- **Known limitation:** because of that, pictures are dropped from the output of every route that goes through the two-stage pandoc pipeline (a warning is returned, and `/api/formats`/`/api/preview` announce it before upload). Only pictures embedded as `data:image/png|jpeg|gif|webp;base64,...` URLs are kept; embedded or linked files are not, and raw HTML/LaTeX is dropped too. Affected routes: **md, html, docx, odt, epub -> docx, odt, epub** (except docx<->odt, which LibreOffice converts and keeps pictures), and therefore also **md/html/epub -> pdf** (via docx). This is pending a decision on adopting a newer upstream pandoc, which can run those writers fully sandboxed.
- Zip-based uploads (docx/odt/epub/xlsx/ods) are rejected (HTTP 422) if they expand past 1 GB, or past 50 MB at a compression ratio above 200:1, or hold more than 20,000 entries.
- Tool runs are bounded: each tool has `CONVERTER_TOOL_TIMEOUT_SECONDS`, the whole job has a wall-clock budget (4 x tool timeout + 90 s), killing the whole process group on any timeout. Pandoc heap is capped at 1 GB. A job stuck in `processing` after a worker crash is reported as failed.
- Capacity: `POST /api/jobs` returns 503 when free disk under the data dir is below `CONVERTER_MIN_FREE_DISK_MB` (1024) or more than `CONVERTER_MAX_QUEUE_LENGTH` (200) jobs are queued.
- Memory: `tmpfs` is RAM. The worker's `/tmp` (512 MB) + `$HOME` (64 MB) + a ~800 MB job peak fit inside its 2 GB limit. The api spools uploads to the on-disk `spool` volume (`TMPDIR=/spool`), not to RAM.
- Settings shared by api, worker and cleanup (TTL, timeouts, limits) come from one `x-converter-env` block in `docker-compose.yml`; override with environment variables such as `CONVERTER_JOB_TTL_SECONDS`.
- Some chains are blocked because they can never produce a useful file: GIF -> audio, image -> txt, video -> still image.
- `GET /api/formats` returns formats, targets, per-pair `warnings` and per-option `options` (names, ranges, applicable targets); `GET /api/preview?source=&target=` returns the warnings for one pair.

## Deploying behind a reverse proxy

The bundled `web` service (`web/nginx.conf`) is the proxy: it serves the web app and forwards `/api/` to the API, which is not published. `deploy/nginx.conf` is only a reference for fronting the API without the web app.

- **TLS:** terminate TLS in front of port 8080 (the compose file binds it to `127.0.0.1`). Set `TRUSTED_PROXY_IPS` only if you add another proxy in front of it.
- **Upload size:** the limit lives in `web/nginx.conf` (`client_max_body_size`) and must match `CONVERTER_MAX_UPLOAD_MB` (default 200): x 1 MiB + a few KB for multipart overhead (209723392). Keep the two in sync.
- **Timeouts:** client body/send/read/connect timeouts are set in `web/nginx.conf`. Do not leave nginx defaults of "unlimited" on uploads.
- **Client IP / rate limiting:** the API rate-limits on the peer address. uvicorn runs with `--proxy-headers --forwarded-allow-ips=$TRUSTED_PROXY_IPS`; the default is the `web` container's fixed address `172.30.0.10` on the `backend` network (subnet `172.30.0.0/24`). **Never use `*`:** any client could then spoof `X-Forwarded-For` and bypass the limit. nginx overwrites `X-Forwarded-For` with `$remote_addr` rather than appending.
- **Docker Desktop (Windows/Mac):** every client appears as the NAT gateway address, so all clients share one rate-limit key. Linux hosts are unaffected.
- **Server-sent events** (`/api/jobs/<id>/events`): `proxy_buffering off`, HTTP/1.1, a read timeout above `CONVERTER_SSE_MAX_SECONDS` (300), and at most 5 concurrent streams per client IP (`limit_conn`).

Design: `docs/superpowers/specs/`. Plans: `docs/superpowers/plans/`.
