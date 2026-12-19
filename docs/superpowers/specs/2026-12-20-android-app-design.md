# Android app (APK) — design

Status: **implemented** (Android debug APK, built and emulator-tested; real-phone testing pending, see the README checklist). iOS is a later phase.

## Plan-level rulings (as built)

- **Allowed servers:** only `https://*.trycloudflare.com`, plus `http://localhost` and `http://10.0.2.2` (emulator/testing). LAN ranges are not supported; a LAN IP or custom domain needs a code change and a rebuild. The same list drives the launcher validation, Capacitor `allowNavigation` and the Android network security config.
- **Health check:** done with native `CapacitorHttp`, not `fetch`.
- **Build:** no SDK/JDK is installed by the project; it needs Android SDK platform 34, build-tools 34 and JDK 17+ (built with 21) already present.
- **minSdkVersion 29** (Android 10+): DownloadManager needs no storage permission from API 29, so INTERNET is the only permission.
- **Back button:** handled natively (`webView.canGoBack() ? goBack() : finish()`); the launcher navigates with `location.replace` so Back never returns to it.
- **Downloads:** same-origin URLs under `/api/jobs/` only, saved with DownloadManager to Downloads.

## Goal

An installable Android app ("Convertly") that gives a phone the full web UI (converter + 18 PDF tools),
talking to the Docker backend running on the owner's PC, reached through a free Cloudflare quick tunnel.
No accounts, no data stored in the app.

## Decisions (from the user)

- Backend host: **tunnel from the owner's PC** (free; only works while the PC and Docker run). A VPS is a later option.
- Build **Android first**; iPhone later (needs an Apple Developer account, $99/yr, and a Mac or cloud build).
- Wrapper: **Capacitor** (same project can later add iOS).

## Refinement of the approved design (and why)

The chat design said "make the web app work with a full-URL API base + CORS/CSP changes". That is
needlessly invasive. Instead the app is a **thin shell that navigates its WebView to the tunnel URL**:

- The web UI is then served same-origin by the existing nginx, so `api.ts`/`toolsApi.ts` (relative `/api/...`),
  the strict CSP (`default-src 'self'`, `connect-src 'self'`), the service worker and the PWA manifest all
  stay **unchanged**. No CORS, no API-base setting, no web-code changes.
- Cost: the app has no UI of its own offline except a small bundled launcher page; opening it without the
  PC/tunnel running shows a friendly "can't reach your server" screen with a retry button and "change address".

## Components

1. **`mobile/` Capacitor project** (Android platform only for now). App id `systems.digitalflow.convertly`
   is a placeholder (owner may rename); app name "Convertly"; icons/splash generated from `web/public/icons`.
2. **Launcher page** (bundled in the app assets, plain HTML + TS, no inline styles/handlers, textContent only):
   - First run: asks for the server address (the tunnel URL), validates it is `https://` and a plausible host
     (allows `http://` only for `localhost` and `10.0.2.2`, for emulator testing), checks `GET <url>/api/health` (native CapacitorHttp),
     stores **only the URL** in app preferences (never files, passwords or job ids), then navigates the WebView to it.
   - Later runs: opens the saved URL directly. If unreachable: error screen with Retry and Change address.
   - "Change address" is reachable from the error screen (and via a small native menu/long-press is out of scope).
3. **Navigation allow-list**: the WebView may navigate only to the saved server origin (Capacitor
   `allowNavigation` + a native check); anything else opens in the system browser.
4. **Downloads**: Android WebView ignores `Content-Disposition: attachment` unless the app implements a
   `DownloadListener`. Add a small native `DownloadListener` in `MainActivity` using Android `DownloadManager`
   (saves to the public Downloads folder with a notification). Same-origin download URLs only.
5. **File picking**: `<input type=file>` works in the Capacitor WebView; verify multi-select and camera/gallery
   pickers work for the images-to-pdf and merge flows.
6. **Tunnel**: optional `docker compose` profile `tunnel` running `cloudflared tunnel --url http://web:80`
   (official `cloudflare/cloudflared` image, no account). A helper script prints the current
   `https://*.trycloudflare.com` URL from its logs. README documents: URL changes on every start; only run
   it when needed; anyone with the URL can use the converter while it is up (rate limits and 1 h auto-delete stay).
7. **Build**: debug APK via Gradle (`npx cap sync android` then `gradlew assembleDebug`); output copied to
   `mobile/dist/convertly-debug.apk` (git-ignored). Requires an already-installed Android SDK (platform 34, build-tools 34) and JDK 17+ (built with 21); the project does not install them. Release signing key is NOT created now.

## Backend / nginx impact (to verify in the plan, change only if needed)

- Rate limiting is per client IP using `X-Forwarded-For` from the trusted proxy. Through the tunnel every phone may
  appear as the cloudflared container's address, collapsing all clients into one 30/min bucket. Verify what nginx
  forwards; if needed make nginx use the `CF-Connecting-IP` header **only for requests arriving from the cloudflared
  container's address**, never from arbitrary clients (spoofing risk).
- Upload size through a quick tunnel: Cloudflare free plans cap request bodies at ~100 MB; the app's limit is 200 MB.
  Document it (and make the UI error friendly if the tunnel rejects a large upload, if cheap).

## Security

- App stores only the server URL. No passwords, files or job data on-device beyond the OS download.
- `https://` required except `localhost`/`10.0.2.2`; cleartext otherwise disabled (`usesCleartextTraffic=false`, with a
  network security config that allows cleartext only for `localhost` and `10.0.2.2`).
- WebView hardening: JS enabled (needed), file access off, `allowFileAccessFromFileURLs` off, mixed content blocked,
  remote debugging off in release, back button navigates web history then exits.
- No new web-origin permissions; Capacitor plugins are Preferences and SplashScreen plus core CapacitorHttp (no filesystem/camera plugins).

## Testing

- Existing suites keep passing unchanged (web unit + tsc + build, backend, e2e) — the web code is not modified.
- Launcher page: unit tests (Vitest/jsdom) for URL validation, health-check handling, saved-URL flow, error screen,
  no-innerHTML/no-inline-style constraints.
- Android: `gradlew assembleDebug` succeeds; the APK is installable. Optional emulator smoke test if an AVD exists.
- Real-device verification (install the APK, enter the tunnel URL, convert a file, merge two PDFs, download the result)
  is done by the owner; the report lists exact steps. We cannot claim device-tested behaviour without it.

## Out of scope

iOS build, Play Store/release signing, push notifications, offline conversion, a hosted/VPS deployment, auth.
