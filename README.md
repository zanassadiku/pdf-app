# Universal File Converter

Free converter for documents, images, audio/video and spreadsheets. Files are deleted automatically after 1 hour. No accounts.

## Run it

    docker compose up --build

The API is then at http://localhost:8000 (docs at http://localhost:8000/docs).

## Try it

    curl -F file=@notes.md -F target=docx http://localhost:8000/api/jobs
    curl http://localhost:8000/api/jobs/<job_id>
    curl -OJ http://localhost:8000/api/jobs/<job_id>/download

## Test it

    docker compose --profile test run --rm tests

The suite needs the real tools (LibreOffice, pandoc, ffmpeg, poppler, librsvg), so run it in Docker; it should finish with no skips.

## Hardening in the Compose stack

- `redis` is only on the internal `backend` network (not published to the host).
- `worker` and `cleanup` are on the `internal: true` network: no outbound internet. The worker runs as uid 10001, with a read-only root filesystem, `cap_drop: ALL`, `no-new-privileges`, 2 GB / 2 CPU limits (one job peaks around 600-800 MB) and tmpfs for `/tmp` and `$HOME` (LibreOffice profile, scratch files).
- `api` is published on `127.0.0.1:8000` only; redis is bounded (`--maxmemory 256mb`, `noeviction`) and healthchecked; api/worker wait for a healthy redis.
- Untrusted documents: LibreOffice runs with a fresh profile that disables macros and blocks externally linked images. Pandoc runs with `--sandbox` for every target other than docx/odt/epub. For docx/odt/epub targets Debian's pandoc cannot run its writers sandboxed, so only stage 1 (parsing the upload to a JSON AST) is sandboxed; the AST is then stripped of images, raw nodes and all metadata except title/author/date/lang before an unsandboxed stage 2 writes the file.
- **Known limitation:** because of that, images are dropped from output when converting *to* docx, odt or epub (a warning is returned). This is pending a decision on adopting a newer upstream pandoc, which can run those writers fully sandboxed.

## Deploying behind a reverse proxy

`deploy/nginx.conf` is an example. Requirements (a proxy is not part of the compose file):

- **Upload size:** `client_max_body_size` = `CONVERTER_MAX_UPLOAD_MB` (default 200) x 1 MiB + a few KB for multipart overhead (209723392 in the example). Keep the two in sync.
- **Timeouts:** set client body/send/read/connect timeouts (see the example). Do not leave nginx defaults of "unlimited" on uploads.
- **Client IP / rate limiting:** the API rate-limits on the peer address. Start uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy IP or subnet>` (the compose file does this and reads `TRUSTED_PROXY_IPS`, default `127.0.0.1`, i.e. no proxy trusted). **Never use `*`:** any client could then spoof `X-Forwarded-For` and bypass the limit. Make the proxy overwrite `X-Forwarded-For` with `$remote_addr` rather than append.
- **Server-sent events** (`/api/jobs/<id>/events`): `proxy_buffering off`, HTTP/1.1, and a read timeout above `CONVERTER_SSE_MAX_SECONDS` (300).
- Terminate TLS at the proxy. The compose file publishes the api on `127.0.0.1:8000` only; when you add nginx, change this (or drop `ports:` and put the proxy on the same Docker network).

Design: `docs/superpowers/specs/`. Plans: `docs/superpowers/plans/`.
