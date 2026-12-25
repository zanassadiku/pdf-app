# Universal File Converter

Free converter for documents, images, audio/video and spreadsheets. Files are deleted automatically after 1 hour. No account is needed.

## Run it

    docker compose up --build

Open http://localhost:8080 for the web app. It is the only published port (bound to localhost); the API sits behind it at `/api/`.

## Try the API

    curl -F file=@notes.md -F target=docx http://localhost:8080/api/jobs
    curl http://localhost:8080/api/jobs/<job_id>
    curl -OJ http://localhost:8080/api/jobs/<job_id>/download

## Web app

Plain TypeScript bundled by esbuild; no framework. In `web/`: `npm ci && npm test` runs the unit tests; `npm run e2e` runs the Playwright tests (desktop and Pixel 7) and needs the stack running; point it elsewhere with `E2E_BASE_URL` (default `http://127.0.0.1:8080`). The e2e suite uploads a handful of files per run, so keep an eye on the 30 uploads/minute rate limit.

## Test it

    docker compose --profile test run --rm tests

The suite needs the real tools (LibreOffice, pandoc, ffmpeg, poppler, librsvg), so run it in Docker; it should finish with no skips.

## PDF tools

Eighteen PDF tools run through the same queue and worker as the converters. `GET /api/tools` lists them; `POST /api/tools/<id>` takes one or more `files` plus a JSON `options` form field and returns a `job_id` to poll at `/api/jobs/<id>` like any conversion.

- **Organize:** merge, split, remove-pages, extract-pages, organize (reorder), rotate
- **Optimize:** compress, repair, ocr (PDF or image input; eng, deu, fra, spa, ita, por, nld)
- **Edit:** page-numbers, watermark, crop
- **Security:** protect, unlock
- **Convert:** images-to-pdf, pdf-to-images, html-to-pdf, pdf-to-pdfa
- A hidden `thumbnails` tool backs the page picker; its pages are served at `/api/jobs/<id>/pages/<n>`.

**Using the PDF tools in the web app.** The home page is a grid of tool cards grouped by Organize, Optimize, Edit, Security and Convert; the first card, Convert, opens the format converter. Pick a card, drop or browse for files (for merge and images-to-pdf, reorder them with the move up/down buttons), set the options, then press the tool's button. Page-based tools (remove, extract, organize, rotate) show page thumbnails you can click or toggle with the keyboard; the typed page fields stay in sync. When the job finishes, a Download link appears; "Start again" clears the page. Everything is keyboard-operable and each tool has its own URL (`#/t/<id>`).

**Lossless vs rewriting.** Organize, edit and security tools (merge, split, remove/extract/reorder, rotate, page numbers, watermark, crop, protect, unlock) only rearrange or annotate objects with pikepdf and do not re-encode your content. Remove, extract, organize and rotate keep bookmarks, form fields and metadata; merge and split do not carry bookmarks or form fields over, and say so in a warning. These may rewrite content: **compress** (Ghostscript re-encodes images), **repair** when it has to fall back to Ghostscript, **ocr** (rasterises/recompresses pages and adds a text layer) and **pdf-to-pdfa** (Ghostscript). PDF/A output is produced by Ghostscript and is **not validated by an independent validator** (e.g. veraPDF); do not rely on it for archival compliance without checking.

**Passwords.** The password for protect/unlock is held in the job record in Redis until the job finishes, and until the record's TTL if no worker ever runs it. It is scrubbed (`options` replaced by `{}`) when the job ends, whether it succeeds or fails. If the worker is killed mid-job (for example by the out-of-memory killer), the scrub never runs and the password stays in Redis until the record's 1-hour TTL expires. Redis is on the internal network, not persisted (`--save ""`) and not published.

**Limits.** 2000 pages per PDF; 50 megapixels per rendered page (pdf-to-images, thumbnails); merge takes at most 20 files; images-to-pdf at most 50 files; thumbnails cover the first 200 pages; OCR is limited to 300 pages. The total upload limit (`CONVERTER_MAX_UPLOAD_MB`) and the rate limit apply as for conversions.

**Image size.** The PDF tools add Ghostscript, Tesseract (with language packs) and their dependencies to the backend image, an estimated 300-400 MB; the built image measures about 2 GB in total.

**Adding a tool.** Write a `run(files, out_dir, opts, progress)` function that returns a `ToolResult`, then `register(ToolSpec(id, group, title, blurb, accepts, min_files, max_files, output, run, options=(Opt(...),)))` in a module under `backend/app/pdftools/`, and import that module in `backend/app/pdftools/__init__.py`. The API, option validation, password scrubbing and web UI pick it up from the registry.

**Live check.** With the stack running: `docker compose exec -T api env SMOKE_BASE=http://172.30.0.10:8080 python - < scripts/smoke-tools.py` exercises every tool through nginx (it ends by tripping the rate limit, so wait a minute before re-running).

## Phone access via a tunnel

An optional Compose profile, `tunnel`, runs a Cloudflare quick tunnel (`cloudflared`) so a phone app can reach the stack on your PC without opening any router port. It is off by default.

- Start it with `scripts/tunnel-url.sh` (Git Bash/Linux/macOS) or `scripts/tunnel-url.ps1` (PowerShell). The script prints a `https://<random>.trycloudflare.com` URL.
- The URL **changes every time** the tunnel starts.
- While it runs, the converter is **public** at that URL. The per-IP rate limits and the 1-hour file deletion still apply. Stop it when you are done: `docker compose stop tunnel`.
- nginx restores the real client IP from `CF-Connecting-IP`, but only when the request comes from the cloudflared container (172.31.0.2); the header is ignored from any other source. `python scripts/check-realip.py --base http://127.0.0.1:8080` checks that a forged header does not bypass the rate limit (takes about 65 s; pass `--limit N` if you changed `CONVERTER_RATE_LIMIT_PER_MINUTE` from 30).
- Cloudflare's free plan caps request bodies at about 100 MB, lower than the app's 200 MB limit, so very large uploads fail through the tunnel.
- The PC and Docker must be on for the phone to connect.

## Android app

`mobile/` holds "Convertly", a thin Capacitor shell. It bundles only a small launcher page; after you enter the server address, the WebView opens your tunnel URL and the normal web UI is served from there. Nothing is converted on the phone. The app saves the server address, and the WebView also keeps the site's normal browser data (settings such as the theme, cookies, cache) like any browser.

**Prerequisites on the PC:** the Docker stack is running and the tunnel is up (see "Phone access via a tunnel"). The phone must be able to reach the internet.

**Build.** No SDK or JDK is installed by the scripts. They need an Android SDK with platform 34 and build-tools 34, plus JDK 17+ (built with 21), already on the machine. The first build needs internet (npm and Gradle downloads).

- Windows: `powershell -ExecutionPolicy Bypass -File scripts\build-apk.ps1`
- Git Bash/Linux/macOS: `scripts/build-apk.sh` (only syntax-checked so far, not run end to end)

The APK is written to `mobile/dist/convertly-debug.apk` (about 8 MB, git-ignored) and its size and sha256 are printed.

**Install.**

- With USB debugging: `adb install -r mobile/dist/convertly-debug.apk`
- Or copy the APK to the phone and open it; allow "install unknown apps" for the file manager you used.

Requires Android 10 or newer (minSdkVersion 29). That is the first version where DownloadManager can save to Downloads without a storage permission, so the app asks for none; INTERNET is the only permission.

**First run.**

1. On the PC run `scripts/tunnel-url.sh` or `scripts/tunnel-url.ps1` and copy the printed `https://<random>.trycloudflare.com` address.
2. Open Convertly on the phone and type that address. The app checks `<address>/api/health`, saves the address and opens the web UI. Next launches connect to the saved address directly.

**Allowed servers.** Only `https://*.trycloudflare.com` is accepted, plus `http://localhost` and `http://10.0.2.2` (Android emulator host, for testing). LAN IP addresses and custom domains are not supported; using one needs a change in `mobile/src/allowed.ts` and `mobile/capacitor.config.ts` and a rebuild.

**Behaviour.**

- Downloads: only same-origin URLs under `/api/jobs/` are downloaded, by Android DownloadManager into the Downloads folder, with a notification. Other links are ignored.
- Back button: goes back in the web history, and closes the app when there is none. Opening the app from the launcher replaces the launcher page, so Back does not return to the address screen.
- If the server cannot be reached, an error screen offers Retry and Change address.

**Limits.**

- The tunnel URL changes every time the tunnel starts, so you must enter the new address each time.
- The PC and Docker must be on.
- Cloudflare's free plan caps request bodies at about 100 MB; the app's own limit is 200 MB, so large uploads can fail.
- The APK is signed with the Android debug key and is marked debuggable: someone with USB debugging access to the phone can read the app's data (the saved server address and the WebView's browser data). There is no release signing and no Play Store listing; it is sideload only.
- iPhone is not built. It would need an Apple Developer account ($99/yr) and a Mac or a cloud build service.

**Troubleshooting.**

- "Can’t reach your server": check the tunnel is running (`scripts/tunnel-url.*`), that the address is the current one, and that the PC is awake. Use Change address if the URL changed.
- "Use the trycloudflare.com address your computer shows.": the host is not allowed; the address must be one of the allowed forms above.
- No file in Downloads: check the notification shade for a failed download, and that the link was a conversion/tool result.

**Security notes.**

- The app trusts any `https://*.trycloudflare.com` page it is pointed at, and such pages get the app's native bridge. Only type the address your own computer printed.
- The APK is debug-signed and debuggable.
- IPv6 rate limits are per /64 network, not per single address.

### Real-phone test checklist

Everything below has to be done by the owner on a real phone. The emulator run (Pixel_6, Android 36, via `http://10.0.2.2`) covered install, connect, convert PNG to PDF and download to `/sdcard/Download`, Back behaviour and auto-reconnect. Items marked "not yet tested" were never run on any device.

- [ ] Install the APK (adb or file copy); app opens with the splash, then the launcher.
- [ ] Start the tunnel, enter the `https://….trycloudflare.com` address. The web UI loads. (https tunnel path: not yet tested.)
- [ ] Convert one file (for example an image to PDF) using the phone's file picker.
- [ ] Merge two PDFs.
- [ ] Download the result: the file appears in Downloads and a "Downloading to Downloads…" toast shows. (Toast: not yet tested visually.)
- [ ] Back button: from a tool page it returns to the web home page; from the home page it closes the app and does not show the launcher.
- [ ] Close and reopen the app: it reconnects to the saved address.
- [ ] Type a wrong address (for example `https://example.com`): the app rejects it with an error. Then type a well-formed but dead `https://nothing.trycloudflare.com`: the error screen appears; Change address returns to the address form. (Error path and Change address: not yet tested.)
- [ ] Stop the tunnel (`docker compose stop tunnel`) and reopen the app: error screen with Retry and Change address. Restart the tunnel, enter the new address.
- [ ] Airplane mode: opening the app shows the error screen.
- [ ] With the tunnel running, convert a few files from the phone, then run `docker compose logs api` and confirm the logged client IP is the phone's real IP, not a 172.x address.
- [ ] Accounts: tap Log in, sign up with a throwaway email, and confirm the header shows the address and the home page loads. Convert a file, open Account and see it listed. Log out and confirm the header shows Log in again. Close and reopen the app: a logged-in session is still there. After a new tunnel address, log in again.
- [ ] Negative download filter (not yet tested): a link outside `/api/jobs/` or on another origin must not start a download.

## Accounts (optional)

Nobody has to log in. Anonymous use is unchanged. People who sign up with an email and password (the **Log in** button in the header, or `#/signup`) get one thing: a history. `#/account` lists their conversions (kept 30 days) with Download and Delete. Everything else is the same for everyone: 200 MB uploads, 30 jobs a minute (per IP, or per account when logged in), files deleted after 1 hour.

**Storage.** Accounts, sessions and history live in a SQLite file on the new `accounts` Docker volume. That volume holds the only copy, so back it up. The database runs in WAL mode, so stop `api` first (it is the only process that writes to it) to get a consistent copy:

```bash
docker compose stop api
docker run --rm -v pdf-app_accounts:/a -v "$PWD":/b alpine tar czf /b/accounts-backup.tgz -C /a .
docker compose start api
```

**Settings** (set in `.env` or the environment; `docker-compose.yml` passes them to api, worker and cleanup): `CONVERTER_COOKIE_SECURE` (`auto`, `true` or `false`; auto sets `Secure` only for https requests), `CONVERTER_SESSION_DAYS` (30). Raising `CONVERTER_MAX_UPLOAD_MB` also needs `client_max_body_size` raised in `web/nginx.conf` (line 26, currently 209723392 = 200 MiB + overhead), otherwise nginx rejects the upload first; keep the two in sync.

**Email settings** (for password reset; `docker-compose.yml` passes them to `api` only): `CONVERTER_PUBLIC_URL` (the site's address, e.g. `https://convert.example.com`, used in the emailed link), `CONVERTER_SMTP_HOST`, `CONVERTER_SMTP_PORT` (587), `CONVERTER_SMTP_USER`, `CONVERTER_SMTP_PASSWORD`, `CONVERTER_SMTP_FROM` (the sender address), `CONVERTER_SMTP_SECURITY` (`starttls`, `ssl` or `none`), `CONVERTER_RESET_TTL_SECONDS` (1800). Either of these works:

- **Resend:** host `smtp.resend.com`, port 587, user `resend`, password = your API key. Set `CONVERTER_SMTP_FROM` to an address on a domain you verified with Resend.
- **Gmail:** host `smtp.gmail.com`, port 587, user = your Gmail address, password = an app password (not your normal one).

To send mail, `api` is also on the `mail` network, which has outbound internet.

**Honest limits.**

- **Forgot password** emails a reset link that works once, for 30 minutes; using it sets the new password and logs out every other session. It needs `CONVERTER_PUBLIC_URL` and the SMTP settings; without them nothing is sent and the link is only written to the `api` log.
- There is no email check at signup, so anyone can sign up with someone else's address (and that address's owner can then take the account over with a reset).
- Signup reveals whether an email is already registered (login does not).
- A login belongs to one address. A new tunnel URL means logging in again.
- Job links still work for anyone who has them, for as long as the files are kept.
- One SQLite writer: fine for one `api` process, revisit before running several.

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
