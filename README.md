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
- Untrusted documents: pandoc runs with `--sandbox`; LibreOffice runs with a fresh profile that disables macros and blocks externally linked images.

## Deploying behind a reverse proxy

`deploy/nginx.conf` is an example. Requirements (a proxy is not part of the compose file):

- **Upload size:** `client_max_body_size` = `CONVERTER_MAX_UPLOAD_MB` (default 200) x 1 MiB + a few KB for multipart overhead (209723392 in the example). Keep the two in sync.
- **Timeouts:** set client body/send/read/connect timeouts (see the example). Do not leave nginx defaults of "unlimited" on uploads.
- **Client IP / rate limiting:** the API rate-limits on the peer address. Start uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy IP or subnet>` (the compose file does this and reads `TRUSTED_PROXY_IPS`, default `127.0.0.1`, i.e. no proxy trusted). **Never use `*`:** any client could then spoof `X-Forwarded-For` and bypass the limit. Make the proxy overwrite `X-Forwarded-For` with `$remote_addr` rather than append.
- **Server-sent events** (`/api/jobs/<id>/events`): `proxy_buffering off`, HTTP/1.1, and a read timeout above `CONVERTER_SSE_MAX_SECONDS` (300).
- Terminate TLS at the proxy and stop publishing port 8000 to the host (use the proxy's network instead of `ports:`).

Design: `docs/superpowers/specs/`. Plans: `docs/superpowers/plans/`.
