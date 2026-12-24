#!/usr/bin/env sh
# Build the Convertly Android debug APK -> mobile/dist/convertly-debug.apk
# Needs JDK 17+ and the Android SDK (platform 34, build-tools 34).
# Optional: CONVERTLY_SERVER=https://x.trycloudflare.com fills that address in for the user.
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
mobile="$root/mobile"

if [ ! -f "$mobile/android/local.properties" ]; then
  sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
  if [ -z "$sdk" ]; then
    if [ -n "${LOCALAPPDATA:-}" ]; then sdk="$LOCALAPPDATA/Android/Sdk"; else sdk="$HOME/Android/Sdk"; fi
  fi
  [ -d "$sdk" ] || { echo "Android SDK not found at $sdk (set ANDROID_HOME)" >&2; exit 1; }
  command -v cygpath >/dev/null 2>&1 && sdk=$(cygpath -m "$sdk")
  printf 'sdk.dir=%s\n' "$sdk" > "$mobile/android/local.properties"   # git-ignored
fi

cd "$mobile"
npm ci
npm run build
npx cap sync android
(cd android && sh ./gradlew assembleDebug)

mkdir -p dist
cp android/app/build/outputs/apk/debug/app-debug.apk dist/convertly-debug.apk
size=$(wc -c < dist/convertly-debug.apk | tr -d ' ')
if command -v sha256sum >/dev/null 2>&1; then hash=$(sha256sum dist/convertly-debug.apk | cut -d' ' -f1)
else hash=$(shasum -a 256 dist/convertly-debug.apk | cut -d' ' -f1); fi
echo "APK:    $mobile/dist/convertly-debug.apk"
echo "Size:   $size bytes"
echo "SHA256: $hash"
echo "Server: ${CONVERTLY_SERVER:-(none, the app asks)}"
