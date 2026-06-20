#!/usr/bin/env bash
# Start the Vite LAN preview dev server, auto-pointing its API proxy at the
# CURRENT transcriber_api container IP.
#
# Why: the API container is Docker-internal (port 8002 is `expose`, not
# published to the host), and its IP changes on every `docker compose up`.
# Hardcoding the IP makes login 502 after a stack restart. This script
# re-resolves the IP at launch, so it's always correct.
#
# Usage:  cd frontend && ./preview.sh [port]
#   default port = 5174
#
# Affects the dev server ONLY. Production builds never use the proxy.

set -euo pipefail

API_CONTAINER="transcriber_api"
API_PORT=8002
PREVIEW_PORT="${1:-5174}"

# 1) Make sure the API container is up
if ! docker ps --format '{{.Names}}' | grep -qx "$API_CONTAINER"; then
  echo "✗ $API_CONTAINER is not running. Start the stack first:  docker compose up -d" >&2
  exit 1
fi

# 2) Resolve its current IP on the Docker network
API_IP="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$API_CONTAINER" 2>/dev/null)"
if [ -z "$API_IP" ]; then
  echo "✗ Could not resolve $API_CONTAINER IP via docker inspect." >&2
  exit 1
fi

TARGET="http://${API_IP}:${API_PORT}"
echo "→ API at $TARGET   (preview on http://0.0.0.0:${PREVIEW_PORT})"

# 3) Launch Vite with the proxy pointed at the live API
VITE_PROXY_TARGET="$TARGET" exec ./node_modules/.bin/vite --port "$PREVIEW_PORT" --host 0.0.0.0
