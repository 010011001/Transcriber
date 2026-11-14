#!/usr/bin/env bash
# =============================================================================
# SoundInked — EC2 deploy script (idempotent).
# Run on the app host from the repo root (/mnt/external/Projects/Transcriber), either by hand
# or by the GitHub Actions deploy workflow over SSH.
#
# Safe by design:
#   - `git reset --hard origin/main` only touches tracked files. `.env`,
#     `uploads/`, and `static/` are gitignored, so they are NEVER clobbered.
#   - Rebuilds the Docker image ONLY when Dockerfile/requirements change.
#   - Rebuilds the frontend ONLY when frontend/ changes.
#   - app/ and hermes/ are bind-mounted (not baked into the image) into every
#     container — api, all 8 workers, hermes-worker, celery-beat. When those
#     paths change but no image rebuild was triggered, the affected containers
#     are restarted so the already-running process picks up the new code
#     (Python caches imports in memory for the life of the process — editing
#     the file on disk does not reload it on its own).
#   - Verifies /health before declaring success (non-zero exit on failure so CI
#     goes red).
# =============================================================================
set -euo pipefail

cd "$(dirname "$0")/.."   # repo root, regardless of where it's invoked from

echo "==> Deploy starting in $(pwd)"

BEFORE="$(git rev-parse HEAD)"
echo "==> Current commit: ${BEFORE}"

echo "==> Fetching and resetting to origin/main"
git fetch origin main
git reset --hard origin/main

AFTER="$(git rev-parse HEAD)"
echo "==> New commit:     ${AFTER}"

if [ "${BEFORE}" = "${AFTER}" ]; then
  echo "==> No new commits. Re-applying current state (idempotent)."
  CHANGED=""
else
  CHANGED="$(git diff --name-only "${BEFORE}" "${AFTER}")"
fi

REBUILD_IMAGE=false
REBUILD_FRONTEND=false
RESTART_SOURCE=false
RELOAD_NGINX=false

if echo "${CHANGED}" | grep -qE '^(Dockerfile|requirements.*\.txt)$'; then
  REBUILD_IMAGE=true
fi
if echo "${CHANGED}" | grep -qE '^frontend/'; then
  REBUILD_FRONTEND=true
fi
if echo "${CHANGED}" | grep -qE '^(app|hermes)/'; then
  RESTART_SOURCE=true
fi
# nginx.conf is bind-mounted read-only into the nginx container; editing the file
# on disk does NOT reload the running nginx, and `docker compose up -d` won't
# recreate the container either (the mount path is unchanged). So on an nginx.conf
# change we validate the new config and hot-reload nginx explicitly. Closes the gap
# where a CSP/header edit pushed to main silently never went live.
if echo "${CHANGED}" | grep -qE '^nginx\.conf$'; then
  RELOAD_NGINX=true
fi

# Self-healing guards (cover first-run / idempotent re-runs where the diff is
# empty but the artifact is missing — e.g. the very first deploy, or after a
# checkout that predated these files):
#   - no built image yet  -> build it
#   - no built frontend yet -> build it
if ! docker image inspect transcriber-api:latest >/dev/null 2>&1; then
  echo "==> No transcriber-api image found — forcing image build"
  REBUILD_IMAGE=true
fi
if [ ! -f static/index.html ]; then
  echo "==> No built frontend (static/index.html missing) — forcing frontend build"
  REBUILD_FRONTEND=true
fi

# A source-only recreate can leave a changed dependency pin unapplied. Check
# actual downloader executables even when this deploy has an empty Git diff.
expected_ytdlp_version="$(sed -n 's/^yt-dlp==//p' requirements.txt)"
if [ -z "${expected_ytdlp_version}" ]; then
  echo "!! requirements.txt must pin yt-dlp exactly"
  exit 1
fi
mapfile -t downloader_services < <(docker compose config --services | while read -r svc; do
  case "$svc" in api|worker-*|hermes-worker|celery-beat) echo "$svc" ;; esac
done)
for svc in "${downloader_services[@]}"; do
  actual_ytdlp_version="$(docker compose exec -T "$svc" yt-dlp --ignore-config --version 2>/dev/null || true)"
  if [ "${actual_ytdlp_version}" != "${expected_ytdlp_version}" ]; then
    echo "==> ${svc}: downloader version differs from ${expected_ytdlp_version} — forcing image build"
    REBUILD_IMAGE=true
    break
  fi
done

if [ "${REBUILD_FRONTEND}" = true ]; then
  echo "==> Rebuilding the frontend bundle"
  ( cd frontend && npm ci && npm run build )
else
  echo "==> frontend/ unchanged and bundle present — skipping frontend build"
fi

if [ "${REBUILD_IMAGE}" = true ]; then
  echo "==> Rebuilding image"
  docker compose build
else
  echo "==> Image inputs unchanged and image present — skipping image build (live bind mounts)"
fi

# Mark a deploy window that OUTLIVES the full restart ripple. The api can pass
# /health while the 8 Celery workers are still re-registering (their healthcheck
# has a 30s start_period), so the worker_liveness + external probe checks must
# stay suppressed past that. We set a generous TTL and let it EXPIRE naturally —
# we deliberately do NOT delete it the instant /health passes (that was the old
# bug that let "0/8 workers" page during a deploy). The Sentry sweep runs every
# 120s, so 300s guarantees the next 1-2 sweeps see the deploy flag.
echo "==> Marking deploy-in-progress (suppresses Hermes Sentry false alerts through full restart settle)"
docker compose exec -T redis redis-cli SET sentry:deploy_in_progress 1 EX 300 >/dev/null 2>&1 || true

echo "==> Bringing the stack up (docker compose up -d)"
docker compose up -d

# Wait for one compose service to report healthy. Returns non-zero on timeout so
# a rolling restart can stop rather than carry a bad change across every worker.
wait_healthy() {
  local svc="$1" limit="${2:-90}" cid status waited=0
  cid="$(docker compose ps -q "$svc" 2>/dev/null)"
  [ -z "$cid" ] && { echo "    !! ${svc}: no container found"; return 1; }
  while [ "${waited}" -lt "${limit}" ]; do
    status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$cid" 2>/dev/null)"
    case "$status" in
      healthy) echo "    ${svc}: healthy after ${waited}s"; return 0 ;;
      none)    echo "    ${svc}: running (no healthcheck defined)";  return 0 ;;
      *)       ;;   # starting / unhealthy — keep waiting
    esac
    sleep 3; waited=$((waited + 3))
  done
  echo "    !! ${svc}: still '${status}' after ${limit}s"
  return 1
}

if [ "${RESTART_SOURCE}" = true ] && [ "${REBUILD_IMAGE}" = false ]; then
  echo "==> app/ or hermes/ changed (bind-mounted, no image rebuild) — restarting to load new code"

  # The api is a single container behind one nginx upstream, so it cannot be
  # rolled — restarting it is unavoidably a brief gap. Do it first: it is the
  # user-facing half, so a failure here should surface before eleven containers
  # have been cycled.
  echo "  -> api (single instance, brief gap)"
  docker compose restart api
  wait_healthy api 90 || { echo "!! api did not come back healthy"; docker compose logs --tail=40 api; exit 1; }

  # Workers consume from a Redis queue rather than serving inbound traffic, so
  # they can be cycled ONE AT A TIME — at no point are there zero consumers.
  # Previously all eight bounced together, leaving a window with no workers at
  # all; queued jobs were only delayed, never lost, but there is no reason to
  # accept even that. stop_grace_period is 120s, so a worker mid-transcription
  # finishes its job before exiting.
  #
  # Waiting for health between each is what makes this ROLLING rather than
  # merely sequential, and stopping on the first failure is deliberate: the new
  # code is already on disk (bind mount), so aborting leaves the remaining
  # workers running the OLD process — degraded, but still consuming the queue.
  # Carrying a broken change across all eight would be strictly worse.
  for w in "${downloader_services[@]}"; do
    case "$w" in worker-*|hermes-worker) ;; *) continue ;; esac
    echo "  -> ${w}"
    docker compose restart "$w"
    if ! wait_healthy "$w" 90; then
      echo "!! ${w} did not come back healthy — stopping the roll."
      echo "!! Remaining workers are still up on the previous process; the queue is still being consumed."
      docker compose logs --tail=40 "$w"
      exit 1
    fi
  done

  echo "  -> celery-beat (scheduler, single instance)"
  docker compose restart celery-beat
  wait_healthy celery-beat 90 || echo "    !! celery-beat unhealthy — scheduled sweeps may not run"

elif [ "${RESTART_SOURCE}" = true ]; then
  echo "==> app/ or hermes/ changed, but image was rebuilt — 'docker compose up -d' already recreated containers with new code"
fi

if [ "${RELOAD_NGINX}" = true ]; then
  echo "==> nginx.conf changed — validating, then RECREATING the nginx container"
  # Validate FIRST against the freshly-checked-out file (a bad config must not take
  # the site down). We RECREATE rather than `nginx -s reload`: the running nginx
  # container was created before this config existed, and an in-place reload on the
  # long-lived container did NOT pick up the bind-mounted file change on prod
  # (verified 2026-06-29 — reload logged success but the origin still served the
  # old config; a fresh container loads it correctly). --force-recreate guarantees
  # the new config is loaded, matching a clean `up`.
  if docker compose run --rm --no-deps --entrypoint nginx nginx -t -c /etc/nginx/nginx.conf; then
    docker compose up -d --force-recreate --no-deps nginx
    echo "==> nginx container recreated with new config"
    sleep 2
    # ORIGIN self-check (bypasses Cloudflare): prove the new nginx emits the
    # security headers on the SPA host. If present here but absent at the public
    # edge, the stripping is Cloudflare-side, not nginx. Logged, not fatal.
    echo "==> Origin header self-check (nginx -> localhost, Host: soundinked.com):"
    if docker compose exec -T nginx wget -qS -O /dev/null --header="Host: soundinked.com" http://127.0.0.1/ 2>&1 | grep -i "content-security-policy"; then
      echo "    origin EMITS Content-Security-Policy (any edge-level absence is Cloudflare)."
    else
      echo "    origin does NOT emit CSP — investigate nginx config, not Cloudflare."
    fi
  else
    echo "!! nginx config test FAILED — leaving the running nginx in place and failing the deploy"
    exit 1
  fi
fi

echo "==> Health check (api /health)"
ok=false
for i in $(seq 1 10); do
  if docker compose exec api curl -fsS http://localhost:8002/health >/dev/null 2>&1; then
    ok=true
    break
  fi
  echo "    attempt ${i}/10 not ready yet; retrying in 3s..."
  sleep 3
done

if [ "${ok}" != true ]; then
  echo "!! Health check FAILED. Recent api logs:"
  docker compose logs --tail=50 api || true
  exit 1
fi

for svc in "${downloader_services[@]}"; do
  actual_ytdlp_version="$(docker compose exec -T "$svc" yt-dlp --ignore-config --version)"
  if [ "${actual_ytdlp_version}" != "${expected_ytdlp_version}" ]; then
    echo "!! ${svc}: downloader version mismatch after deploy; expected ${expected_ytdlp_version}"
    exit 1
  fi
done

# NOTE: we intentionally do NOT delete sentry:deploy_in_progress here. It expires
# on its own (EX 300 above) so the suppression window covers the workers still
# settling after /health goes green. Deleting it early is what let Hermes page
# "0/8 workers" / "endpoint unhealthy" mid-deploy.

echo "==> Deploy OK: ${BEFORE} -> ${AFTER} (image_rebuilt=${REBUILD_IMAGE}, frontend_rebuilt=${REBUILD_FRONTEND}, source_restarted=${RESTART_SOURCE}, nginx_reloaded=${RELOAD_NGINX})"
