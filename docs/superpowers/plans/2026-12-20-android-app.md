# Android App (APK) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An installable Android debug APK ("Convertly") that opens the existing web UI served by the owner's Docker stack through a free Cloudflare quick tunnel.

**Architecture:** A Capacitor (v6) Android shell in `mobile/` with a tiny bundled launcher page. The launcher stores only the server URL, health-checks it through the native HTTP layer (no CORS needed), then navigates the WebView to it, so the web UI stays same-origin and `web/` is not modified. An optional `tunnel` compose profile runs `cloudflared`; nginx restores the real client IP from `CF-Connecting-IP` only for requests coming from the tunnel container.

**Tech Stack:** Capacitor 6 (`@capacitor/core`, `@capacitor/cli`, `@capacitor/android`, `@capacitor/preferences`, `@capacitor/splash-screen`), TypeScript + esbuild + Vitest/jsdom (same toolchain as `web/`), Java 21 + Gradle (wrapper) + Android SDK platform 34 / build-tools 34.0.0 (already installed at `%LOCALAPPDATA%\Android\Sdk`), Docker `cloudflare/cloudflared`.

**Spec:** `docs/superpowers/specs/2026-12-20-android-app-design.md`

## Global Constraints

- `web/` source (`web/src`, `web/public`) is NOT modified; its CSP (`default-src 'self'`, `connect-src 'self'`) is NOT loosened. Only `web/nginx.conf` (real-IP) and the compose file may change on the server side.
- Plan-level rulings (override the spec where they differ; edit the spec in Task 4 to match):
  1. Allowed servers are exactly `*.trycloudflare.com` (https) plus `localhost` and `10.0.2.2` (http, for emulator/testing). LAN IP ranges are NOT supported (Android network-security-config cannot express IP ranges, and `allowNavigation` must stay a static allow-list). A custom domain needs editing one constant and rebuilding.
  2. Health check uses Capacitor's built-in `CapacitorHttp` (native, bypasses CORS), not `fetch`.
  3. No Android SDK/JDK install is needed (platform 34, build-tools 34.0.0, JDK 21 are present). If the SDK turns out to be unusable, STOP and ask the owner before installing anything.
- Launcher page: plain HTML/CSS/TS, no `innerHTML`, no inline styles or handlers, `textContent` for all text, strict CSP meta tag, keyboard operable, `prefers-reduced-motion` respected, same Rose Gold look as the web UI (read `web/public/styles.css` tokens; do not import it).
- The app stores ONLY the server URL (Capacitor Preferences). No files, passwords or job ids.
- Release builds: `allowBackup=false`, WebView debugging off, cleartext off except `localhost`/`10.0.2.2`, no extra Capacitor plugins beyond the list above.
- Never `docker compose down -v`. An unrelated container may hold host port 8080; the Convertly stack may be published on 8090 through an uncommitted scratch override — do not commit overrides, do not stop containers you did not start. Stop only the `cloudflared` service you started.
- Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- Generated/large outputs are git-ignored: `mobile/node_modules`, `mobile/android/build`, `mobile/android/app/build`, `mobile/android/.gradle`, `mobile/android/local.properties`, `mobile/dist`, `mobile/www/launcher.js`.

---

### Task 1: Tunnel profile, real client IP, helper scripts

**Files:**
- Modify: `docker-compose.yml`, `web/nginx.conf`, `README.md`
- Create: `scripts/tunnel-url.sh`, `scripts/tunnel-url.ps1`, `scripts/check-realip.py`

**Interfaces:**
- Produces: compose service `tunnel` (profile `tunnel`), network `tunnel` (non-internal, subnet `172.31.0.0/24`, tunnel at `172.31.0.2`), nginx trusting `CF-Connecting-IP` only from `172.31.0.2`.

- [ ] **Step 1: compose.** Add network `tunnel: { ipam: { config: [{ subnet: 172.31.0.0/24 }] } }` (NOT internal: cloudflared needs internet). Add `tunnel` to the `web` service's networks (`tunnel: {}`; `web` already has fixed `backend` and `default`). Add service:
  ```yaml
  tunnel:
    profiles: [tunnel]
    image: cloudflare/cloudflared:2024.12.2   # pin a current release tag that exists; verify with `docker pull`
    command: ["tunnel", "--no-autoupdate", "--url", "http://web:8080"]
    depends_on:
      web: { condition: service_healthy }
    networks:
      tunnel: { ipv4_address: 172.31.0.2 }
    read_only: true
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]
    mem_limit: 128m
    restart: unless-stopped
  ```
- [ ] **Step 2: nginx.** At the top of the `server` block add
  ```nginx
  set_real_ip_from 172.31.0.2;     # the cloudflared container only
  real_ip_header   CF-Connecting-IP;
  real_ip_recursive off;
  ```
  The existing `proxy_set_header X-Forwarded-For $remote_addr` then forwards the restored client IP; `limit_conn_zone $binary_remote_addr` also uses it. Requests from any other source must IGNORE a forged `CF-Connecting-IP` (that is the spoofing guarantee).
- [ ] **Step 3: scripts.** `scripts/tunnel-url.sh` and `.ps1`: run `docker compose --profile tunnel up -d tunnel` (document that it starts a PUBLIC URL), poll `docker compose logs tunnel` for the first `https://[a-z0-9-]+\.trycloudflare\.com` (up to 60 s), print it, and print the reminder "Stop it with: docker compose stop tunnel". They never print anything else from the logs.
- [ ] **Step 4: `scripts/check-realip.py`** (stdlib only; args: `--base URL`): sends `GET /api/health` with a forged `CF-Connecting-IP: 203.0.113.9` and checks (via `docker compose exec`/api logs is NOT allowed to be required) — implement the check as: forged header from the host (non-tunnel source) must not change the rate-limit identity. Concretely: make the rate limit trip using requests with varying forged `CF-Connecting-IP` values (more than `CONVERTER_RATE_LIMIT_PER_MINUTE` upload attempts to an endpoint that is rate-limited — find which in `backend/app/main.py`/`api_common.py`); if the forged values were honoured they would never trip, so the script asserts a 429 appears. Wait ~1 minute afterwards so later tests are not affected; print PASS/FAIL.
- [ ] **Step 5: verify live (brief, then stop the tunnel).** Rebuild/restart `web` (`docker compose up -d --build web`, with the scratch port override if 8080 is taken), run `check-realip.py` against the local port, start the tunnel with the script, `curl -fsS <tunnel-url>/api/health` and load `<tunnel-url>/` (expect the app HTML), run `check-realip.py --base <tunnel-url>` is NOT required; instead send two requests through the tunnel and confirm via `docker compose logs api` (or access log) that the client IP seen is NOT `172.31.0.2`/`172.30.0.10`. Then `docker compose stop tunnel` and confirm the URL is dead. Record the evidence in the report. If cloudflared cannot reach the internet or the image tag does not exist, STOP and report BLOCKED with the exact error.
- [ ] **Step 6: README.** New "Phone access via a tunnel" section: what it is, `scripts/tunnel-url.*`, URL changes every start, public while running (rate limits + 1 h deletion still apply, stop when done), Cloudflare free body cap ~100 MB vs the app's 200 MB, requires the PC and Docker to be on.
- [ ] **Step 7: run** the existing backend/web suites are untouched (web image build runs `npm test`; make sure `docker compose build web` still succeeds). **Commit** `feat(tunnel): cloudflared profile with real-client-IP restoration`.

---

### Task 2: `mobile/` project and launcher page

**Files:**
- Create: `mobile/package.json`, `mobile/tsconfig.json`, `mobile/vitest.config.ts`, `mobile/build.mjs`, `mobile/www/index.html`, `mobile/www/launcher.css`, `mobile/src/allowed.ts`, `mobile/src/allowed.test.ts`, `mobile/src/launcher.ts`, `mobile/src/launcher.test.ts`, `mobile/src/main.ts`, `mobile/.gitignore`
- Modify: root `.gitignore` (only if needed)

**Interfaces:**
- Produces `allowed.ts`: `export const ALLOWED_HOST_PATTERNS = ['*.trycloudflare.com', 'localhost', '10.0.2.2'] as const;` `export function parseServerUrl(input: string): {ok: true; url: string; origin: string} | {ok: false; reason: string}` — trims; adds `https://` if no scheme given; accepts `https://` for any allowed host, `http://` ONLY for `localhost` and `10.0.2.2`; rejects userinfo (`user:pw@`), paths/query/fragments are dropped to the origin; host must match a pattern (`*.x` = at least one label before `.x`, no lookalikes such as `evil-trycloudflare.com` or `trycloudflare.com.evil.io`); reasons are short friendly sentences.
- Produces `launcher.ts`: `createLauncher(deps: { prefs: {get(): Promise<string|null>; set(v: string): Promise<void>; clear(): Promise<void>}; http: {get(url: string, timeoutMs: number): Promise<{status: number; body: unknown}>}; go(url: string): void; root: HTMLElement }): { start(): Promise<void>; destroy(): void }` — `start()` reads the saved URL: none → show the address form; saved → show "Connecting…", health-check `<origin>/api/health` (timeout 8 s; ok when status 200 and body has `status` ok-like JSON — check the real `/api/health` response shape in `backend/app/main.py` first), success → `go(url)`; failure → error screen (friendly text, **Try again**, **Change address**). Form submit: validate via `parseServerUrl`, health-check, save ONLY on success, then `go`. Navigation uses `go(url)` (real impl sets `window.location.href`); never navigates to an unvalidated string.
- Produces `main.ts`: wires `@capacitor/preferences` (`Preferences.get/set/remove`, key `server_url`) and `CapacitorHttp.get` from `@capacitor/core`.

- [ ] **Step 1: scaffold** `mobile/` mirroring `web/` tooling (esbuild bundle `src/main.ts` → `www/launcher.js`, Vitest+jsdom, `tsc --noEmit`, `npm test`, `npm run build`). `npm install` the Capacitor 6 packages listed in the Tech Stack (pin 6.x; `@capacitor/android` and `@capacitor/cli` 6.x match each other). `mobile/.gitignore` per Global Constraints.
- [ ] **Step 2: failing tests.** `allowed.test.ts`: accepts `abc-def.trycloudflare.com`, `https://x.trycloudflare.com/`, `x.trycloudflare.com/path?q=1` (→ origin only), `http://localhost:8090`, `http://10.0.2.2:8090`; rejects `http://x.trycloudflare.com` (http not allowed), `https://trycloudflare.com` (no subdomain), `https://evil-trycloudflare.com`, `https://x.trycloudflare.com.evil.io`, `https://user:pw@x.trycloudflare.com`, `ftp://…`, `javascript:alert(1)`, empty, whitespace, `https://192.168.1.5`. `launcher.test.ts` (fake deps): empty prefs → form shown, nothing fetched; valid submit → health check → saved → `go` called once with the origin; failed health check → error shown, NOTHING saved, `go` not called; invalid URL → inline error, no network call; saved URL healthy → straight to `go`; saved URL unreachable → error screen; Try again re-checks; Change address clears prefs and shows the form with the old value cleared; timeout counts as failure; `destroy()` removes listeners (events after destroy do nothing); no element has a `style` attribute; the page text never contains the entered URL userinfo; error text is set via `textContent` (inject `<img onerror>` as the URL → no element created).
- [ ] **Step 3: run, expect failure. Step 4: implement.** `www/index.html` has a strict CSP meta `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'none'; base-uri 'none'; form-action 'none'` (native HTTP does not need `connect-src`), `<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">`, a heading "Convertly", a labelled address field with helper text ("Paste the address your computer shows, e.g. https://….trycloudflare.com"), a connect button, a polite live status region, focus management (focus the field or the error heading). `launcher.css` uses the web UI's Rose Gold tokens (copy values, light + dark via `prefers-color-scheme`), 44 px touch targets, 3:1 control borders, reduced-motion respected.
- [ ] **Step 5: run** `npm test && npx tsc --noEmit && npm run build` in `mobile/`; view the page in a browser at phone width (Playwright screenshot is fine, light + dark) and inspect it. **Commit** `feat(mobile): launcher page with validated server address`.

---

### Task 3: Capacitor Android project, hardening, downloads, APK

**Files:**
- Create: `mobile/capacitor.config.ts`, `mobile/android/**` (generated by `npx cap add android`, then edited), `mobile/resources/` (source icon/splash), `scripts/build-apk.ps1`, `scripts/build-apk.sh`
- Modify: `mobile/package.json` (scripts), `mobile/src/allowed.test.ts` (config-consistency test)

**Interfaces:**
- Consumes: Task 2 (`www/` build output, `ALLOWED_HOST_PATTERNS`).
- Produces: `mobile/dist/convertly-debug.apk` (git-ignored).

- [ ] **Step 1: config.** `capacitor.config.ts`: `appId: 'systems.digitalflow.convertly'`, `appName: 'Convertly'`, `webDir: 'www'`, `server: { androidScheme: 'https', cleartext: false, allowNavigation: [...ALLOWED_HOST_PATTERNS] }`, `plugins: { CapacitorHttp: { enabled: true }, SplashScreen: { launchShowDuration: 600, backgroundColor: '#FBF4F1' } }`, `android: { allowMixedContent: false, webContentsDebuggingEnabled: false, appendUserAgent: 'ConvertlyApp' }`. Add a test asserting `allowNavigation` equals `ALLOWED_HOST_PATTERNS` (import the config; keep it importable without side effects).
- [ ] **Step 4a: generate** with `npx cap add android` (after `npm run build`), then `npx cap sync android`. Set `sdk.dir` in `mobile/android/local.properties` to `%LOCALAPPDATA%\Android\Sdk` (git-ignored). `compileSdk`/`targetSdk` 34, `minSdk` 24 (Capacitor 6 default is fine; keep Capacitor's template variables file).
- [ ] **Step 4b: hardening (AndroidManifest + resources).** `android:allowBackup="false"`, `android:usesCleartextTraffic="false"`, `android:networkSecurityConfig="@xml/network_security_config"` with `res/xml/network_security_config.xml` = base config cleartext NOT permitted + a `domain-config` permitting cleartext ONLY for `localhost` and `10.0.2.2`. Only `INTERNET` permission (no storage/camera permissions: file pick uses the system picker; downloads use DownloadManager). App icons: generate adaptive icons from `web/public/icons/icon-maskable-512.png` / `icon-512.png` (use `@capacitor/assets` as a dev dependency, or hand-place the mipmaps) and a splash in the brand colours; inspect them.
- [ ] **Step 4c: downloads.** In `MainActivity` (Java), after `super.onCreate`, set a `DownloadListener` on `getBridge().getWebView()`: only for URLs whose origin equals the WebView's current origin (`https` + saved host) AND whose path starts with `/api/jobs/`; enqueue an Android `DownloadManager.Request` (`setNotificationVisibility(VISIBILITY_VISIBLE_NOTIFY_COMPLETED)`, `setDestinationInExternalPublicDir(DIRECTORY_DOWNLOADS, filename)`, filename from `URLUtil.guessFileName(url, contentDisposition, mimeType)` sanitised to a plain file name with no path separators) and show a short `Toast` "Saved to Downloads". Any other download URL is ignored (no arbitrary downloads). No cookies/headers needed (the API has no auth). Keep the code small (< ~60 lines) and commented with why.
- [ ] **Step 4d: back button.** Capacitor's default back handling goes back in WebView history then finishes; confirm it does, and that "Change address" remains reachable from the error screen only.
- [ ] **Step 5: build.** Scripts: `scripts/build-apk.ps1` / `.sh`: `cd mobile; npm ci; npm run build; npx cap sync android; cd android; ./gradlew assembleDebug`; copy `app/build/outputs/apk/debug/app-debug.apk` to `mobile/dist/convertly-debug.apk` and print its size + sha256. Gradle wrapper and Maven dependency downloads are expected and allowed; if the build needs an SDK component that is missing (not already in `%LOCALAPPDATA%\Android\Sdk`), STOP and report BLOCKED naming the component — do not install SDK packages.
- [ ] **Step 6: verify.** `aapt`/`apkanalyzer` (from build-tools, if present) or unzip + manifest dump to show: package id, `allowBackup=false`, permissions = only INTERNET, `debuggable` is true only because it is a debug build (note it). Run `npm test && npx tsc --noEmit` in `mobile/` and the unchanged `web` unit suite. If an emulator/AVD already exists (`%LOCALAPPDATA%\Android\Sdk\emulator`, `avdmanager list avd` may be unavailable without cmdline-tools — check `~/.android/avd`), install with `adb install -r`, launch it, point it at the stack via `http://10.0.2.2:<port>`, convert a file and verify the download lands in Downloads; capture screenshots. If no emulator exists, do not create one; say so. Never claim device-tested behaviour you did not run.
- [ ] **Step 7: commit** `feat(mobile): Capacitor Android shell with hardened config, download handler and APK build`.

---

### Task 4: Docs, spec alignment, hand-over

**Files:**
- Modify: `README.md`, `docs/superpowers/specs/2026-12-20-android-app-design.md`

- [ ] **Step 1: README "Android app".** What it is (thin shell over the tunnel), prerequisites (Docker stack + tunnel running on the PC), how to build (`scripts/build-apk.*`), how to install (copy the APK to the phone / `adb install -r mobile/dist/convertly-debug.apk`, allow "install unknown apps" for the file manager used), first-run steps (run `scripts/tunnel-url.*`, type the URL into the app), limits (URL changes each tunnel start, needs PC on, ~100 MB tunnel upload cap, debug-signed APK, no Play Store), troubleshooting (can't reach server, downloads folder), iPhone is not built yet and what it needs ($99/yr Apple Developer account + Mac or cloud build).
- [ ] **Step 2: spec.** Set status to implemented (Android debug APK); record the three plan-level rulings from Global Constraints (allowed hosts, native health check, no SDK install) and replace the spec's "private LAN http" wording.
- [ ] **Step 3: manual verification checklist** in the README for the owner (install, enter URL, convert one file, merge two PDFs, download appears in Downloads, change address, airplane-mode error screen).
- [ ] **Step 4: commit** `docs: Android app guide, spec status`.
