#!/usr/bin/env bash
# =============================================================================
# SoundInked — EC2 deploy script (idempotent).
# Run on the EC2 host from the repo root (/opt/soundinked/app), either by hand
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

if echo "${CHANGED}" | grep -qE '^(Dockerfile|requirements.*\.txt)$'; then
  REBUILD_IMAGE=true
fi
if echo "${CHANGED}" | grep -qE '^frontend/'; then
  REBUILD_FRONTEND=true
fi
if echo "${CHANGED}" | grep -qE '^(app|hermes)/'; then
  RESTART_SOURCE=true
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

echo "==> Marking deploy-in-progress (suppresses Hermes Sentry false alerts during restart)"
docker compose exec -T redis redis-cli SET sentry:deploy_in_progress 1 EX 600 >/dev/null 2>&1 || true

echo "==> Bringing the stack up (docker compose up -d)"
docker compose up -d

if [ "${RESTART_SOURCE}" = true ] && [ "${REBUILD_IMAGE}" = false ]; then
  echo "==> app/ or hermes/ changed (bind-mounted, no image rebuild) — restarting containers to load new code"
  docker compose restart api worker-1 worker-2 worker-3 worker-4 worker-5 worker-6 worker-7 worker-8 hermes-worker celery-beat
elif [ "${RESTART_SOURCE}" = true ]; then
  echo "==> app/ or hermes/ changed, but image was rebuilt — 'docker compose up -d' already recreated containers with new code"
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

docker compose exec -T redis redis-cli DEL sentry:deploy_in_progress >/dev/null 2>&1 || true

echo "==> Deploy OK: ${BEFORE} -> ${AFTER} (image_rebuilt=${REBUILD_IMAGE}, frontend_rebuilt=${REBUILD_FRONTEND}, source_restarted=${RESTART_SOURCE})"
