#!/usr/bin/env bash
# Starts the optional cloudflared quick tunnel and prints its URL.
# WARNING: this makes the converter reachable at a PUBLIC https://*.trycloudflare.com URL until you stop it.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "WARNING: starting the tunnel makes your converter PUBLIC at a trycloudflare.com URL."
echo "Stop it with: docker compose stop tunnel"
# Remove any old tunnel container first (fresh container => fresh logs => fresh URL; web/api/redis untouched).
if ! out=$(docker compose --profile tunnel rm -sf tunnel 2>&1); then
  echo "$out" >&2
  echo "Could not remove the old tunnel container, so the URL would be stale. Stop it with: docker compose stop tunnel" >&2
  exit 1
fi
if ! out=$(docker compose --profile tunnel up -d tunnel 2>&1); then
  echo "$out" >&2
  exit 1
fi

url=""
for _ in $(seq 1 30); do
  url=$(docker compose logs tunnel 2>&1 | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | head -n1 || true)
  [ -n "$url" ] && break
  sleep 2
done

if [ -z "$url" ]; then
  echo "No tunnel URL after 60 s. Check: docker compose logs tunnel. Stop it with: docker compose stop tunnel" >&2
  exit 1
fi
echo "$url"
echo "The converter is now PUBLIC at this URL. Stop it with: docker compose stop tunnel"
