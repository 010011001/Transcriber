#!/usr/bin/env bash
# =============================================================================
# SoundInked — nightly encrypted database backup.
#
# Supabase is on the FREE tier, which includes NO automatic backups. This script
# is therefore the only copy of the database that exists anywhere.
#
# ROTATION: seven fixed slots named by weekday. Each is overwritten once a week,
# so the file count is CONSTANT at 7 and storage never compounds — 7 x ~6 MB
# = ~41 MB, permanently, locally and in R2.
#
#   Why not a single file: a single slot only protects against losing the
#   server. It does NOT protect against damage you fail to notice the same day
#   — a bad migration on Monday spotted on Thursday would already have been
#   copied over three times, destroying the last good state. Seven slots buy a
#   week to notice, for 35 MB more than one slot. To go to a single file anyway,
#   set SLOT to a constant below.
#
# SAFETY: the fresh dump is VALIDATED before it is allowed to replace anything.
# A truncated or empty dump aborts the run and alerts, leaving last week's slot
# intact. Overwriting a good backup with a broken one is the failure this guards.
#
# Install (once):
#   chmod +x scripts/backup_db.sh
#   crontab -e
#   15 3 * * * /mnt/external/Projects/Transcriber/scripts/backup_db.sh >> /var/log/soundinked_backup.log 2>&1
#
# Restore:
#   openssl enc -d -aes-256-cbc -pbkdf2 -in <file>.sql.gz.enc -pass pass:"$BACKUP_PASSPHRASE" \
#     | gunzip | psql "$TARGET_DB_URL"
# =============================================================================
set -uo pipefail

# APP_DIR is derived from this script's own location rather than hardcoded.
# It was "/opt/soundinked/app" until the 2026-09-02 move off EC2; a hardcoded
# path silently followed the app to a machine where it did not exist.
APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
BACKUP_DIR="${BACKUP_DIR:-${APP_DIR}/backups}"
PG_IMAGE="postgres:17-alpine"
LOCAL_KEEP_SLOTS=7
R2_PREFIX="backups"

# Minimum plausible size for a compressed dump. The real one is ~6 MB; anything
# under 1 MB means pg_dump died partway and must not overwrite a good slot.
MIN_BYTES=1048576

# Slot defaults to today's weekday. Overridable so the rotation can be exercised
# without waiting a week, and so an ad-hoc backup can be parked in a named slot
# (e.g. BACKUP_SLOT=pre-migration before something risky).
SLOT="${BACKUP_SLOT:-$(date -u +%a)}"
STAMP="$(date -u '+%Y-%m-%d %H:%M:%SZ')"
NAME="soundinked-${SLOT}.sql.gz.enc"

cd "$APP_DIR" || exit 1
mkdir -p "$BACKUP_DIR"

log() { echo "[$STAMP] $*"; }

# Telegram, using the same parse + response assertion the watchdog uses. The
# reply is CHECKED, not assumed — a revoked token must not look like success.
alert() {
    local text="$1" token chat resp
    token=$(grep -m1 '^TELEGRAM_BOT_TOKEN=' "$APP_DIR/.env" | cut -d= -f2- | tr -d '"'"'"' \r')
    chat=$(grep -m1 '^TELEGRAM_ADMIN_CHAT_ID=' "$APP_DIR/.env" | cut -d= -f2- | tr -d '"'"'"' \r')
    [ -z "$token" ] || [ -z "$chat" ] && { log "WARN cannot alert: telegram creds missing"; return 1; }
    resp=$(curl -sS --max-time 15 -d "chat_id=${chat}" --data-urlencode "text=${text}" \
        "https://api.telegram.org/bot${token}/sendMessage" 2>&1)
    case "$resp" in
        *'"ok":true'*) log "telegram delivered" ;;
        *)             log "WARN telegram NOT delivered: $(echo "$resp" | head -c 160)" ;;
    esac
}

fail() {
    log "FAILED: $1"
    alert "🔴 SoundInked DB BACKUP FAILED

${1}

Slot '${SLOT}' was NOT overwritten — the previous copy is still intact.
Supabase is on the free tier, so this script is the only backup that exists.

On the box:
  tail -30 /var/log/soundinked_backup.log
  ls -lh ${BACKUP_DIR}"
    rm -f "$TMP" 2>/dev/null
    exit 1
}

# Source DB is .env's, unless overridden — which lets the failure path be tested
# against a deliberately unreachable host without editing production .env.
DB_URL="${BACKUP_DB_URL:-$(grep -m1 '^SUPABASE_DB_URL=' "$APP_DIR/.env" | cut -d= -f2- | tr -d '"'"'"' \r')}"
PASS=$(grep -m1 '^BACKUP_PASSPHRASE=' "$APP_DIR/.env" | cut -d= -f2- | tr -d '"'"'"' \r')
[ -z "$DB_URL" ] && fail "SUPABASE_DB_URL not found in .env"
[ -z "$PASS" ]   && fail "BACKUP_PASSPHRASE not found in .env — the dump holds transcripts and emails and must not be written unencrypted"

TMP="${BACKUP_DIR}/.tmp-${SLOT}-$$"

log "starting backup for slot '${SLOT}'"

# ── dump | compress | encrypt, straight to a TEMP file ───────────────────────
# Nothing touches the real slot until the result has been validated.
set -o pipefail
docker run --rm -e PGURL="$DB_URL" "$PG_IMAGE" \
      sh -c 'pg_dump "$PGURL" --no-owner --no-acl' 2>/tmp/pgdump_err.$$ \
  | gzip -9 \
  | openssl enc -aes-256-cbc -pbkdf2 -salt -pass pass:"$PASS" \
  > "$TMP"
PIPE_STATUS="${PIPESTATUS[*]}"

if [ "$PIPE_STATUS" != "0 0 0" ]; then
    ERR=$(head -c 300 "/tmp/pgdump_err.$$" 2>/dev/null)
    rm -f "/tmp/pgdump_err.$$"
    fail "dump/compress/encrypt pipeline failed (exit codes: ${PIPE_STATUS})
${ERR}"
fi
rm -f "/tmp/pgdump_err.$$"

# ── validate BEFORE replacing the slot ───────────────────────────────────────
SIZE=$(stat -c%s "$TMP" 2>/dev/null || echo 0)
[ "$SIZE" -lt "$MIN_BYTES" ] && fail "dump is only ${SIZE} bytes (minimum ${MIN_BYTES}) — refusing to overwrite slot '${SLOT}'"

# Prove it decrypts, gunzips, and carries a real dump — the cheapest possible
# restore test, and the only evidence that the file is openable at all.
#
# ONE pass, and grep -c rather than grep -q, deliberately. grep -q exits on the
# first match and closes the pipe; openssl and gunzip then take SIGPIPE, and
# with pipefail set that reads as a failed pipeline even though the match was
# found. That cost the first production run of this script. grep -c consumes
# the whole stream, so no stage is ever killed early.
TABLES=$(
    set +o pipefail
    openssl enc -d -aes-256-cbc -pbkdf2 -pass pass:"$PASS" -in "$TMP" 2>/dev/null \
      | gunzip 2>/dev/null \
      | grep -c '^CREATE TABLE'
) || true
TABLES=${TABLES:-0}

[ "$TABLES" -lt 20 ] && fail "wrote ${SIZE} bytes but it decrypts to only ${TABLES} tables (expected ~65) — slot '${SLOT}' left untouched"

# ── atomically replace the slot ──────────────────────────────────────────────
mv -f "$TMP" "${BACKUP_DIR}/${NAME}"
log "local slot written: ${NAME} ($(numfmt --to=iec "$SIZE" 2>/dev/null || echo "${SIZE}B"), ${TABLES} tables)"

# ── push off-box to R2, same fixed key so it overwrites too ──────────────────
# boto3 and the R2 credentials already live in the api container; no new deps.
if docker exec -i transcriber_api python -c "
import os, sys, boto3
from botocore.config import Config
s3 = boto3.client('s3',
    endpoint_url=os.getenv('R2_ENDPOINT_URL'),
    aws_access_key_id=os.getenv('R2_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('R2_SECRET_ACCESS_KEY'),
    config=Config(signature_version='s3v4'), region_name='auto')
data = sys.stdin.buffer.read()
if len(data) < ${MIN_BYTES}:
    sys.exit('refusing to upload a short object')
s3.put_object(Bucket=os.getenv('R2_BUCKET_NAME'), Key='${R2_PREFIX}/${NAME}', Body=data)
print('uploaded', len(data), 'bytes')
" < "${BACKUP_DIR}/${NAME}" >/dev/null 2>&1; then
    log "R2 upload OK: ${R2_PREFIX}/${NAME}"
else
    # The local copy succeeded, so this is degraded, not lost. Still alert:
    # off-box is the whole point when the risk being covered is losing the box.
    log "WARN R2 upload failed"
    alert "🟠 SoundInked DB backup: LOCAL copy OK, R2 upload FAILED

Slot '${SLOT}' is safe on the server but there is NO off-box copy for it.
That is the copy that matters if the instance is lost.

  ls -lh ${BACKUP_DIR}"
fi

# ── the slot set is fixed, so this only ever removes strays ──────────────────
find "$BACKUP_DIR" -name '.tmp-*' -mmin +120 -delete 2>/dev/null
COUNT=$(find "$BACKUP_DIR" -name 'soundinked-*.sql.gz.enc' | wc -l)
TOTAL=$(du -sh "$BACKUP_DIR" 2>/dev/null | cut -f1)

log "done — ${COUNT}/${LOCAL_KEEP_SLOTS} slots present, ${TOTAL} total on disk"
exit 0
