#!/usr/bin/env bash
# =============================================================================
# Hermes watchdog — runs on the EC2 HOST, from cron, outside Docker.
#
# Hermes watches the platform. This watches Hermes.
#
# WHY IT IS NOT A CELERY TASK: if celery-beat dies, no beat task runs — including
# a watchdog written as one. It would fail exactly when it is needed. Host cron
# is scheduled by systemd/cron, independent of Docker, celery and the app, so it
# still fires when every container is down.
#
# WHAT IT CANNOT DO: if the whole box dies, this dies with it. Nothing running on
# the box can cover that — it needs an external observer (a healthchecks.io-style
# outbound ping via HERMES_HEARTBEAT_URL is the cheapest option, and the /health/
# hermes endpoint is already live for any external poller that is not a
# datacenter IP, which Cloudflare challenges).
#
# WHAT IT COVERS, which is most real failures:
#   * hermes-worker crashed / wedged
#   * celery-beat stopped scheduling the sweep
#   * a sweep that raises every time (no completed pass -> beat goes stale)
#   * Hermes's model retired, if it breaks the sweep
#   * Docker/compose down entirely
#
# Install (once):
#   crontab -e
#   */15 * * * * /mnt/external/Projects/Transcriber/scripts/hermes_watchdog.sh >> /var/log/hermes_watchdog.log 2>&1
# =============================================================================
set -uo pipefail

# APP_DIR is derived from this script's own location rather than hardcoded.
# It was "/opt/soundinked/app" until the 2026-09-02 move off EC2; a hardcoded
# path silently followed the app to a machine where it did not exist.
APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
STATE_FILE="/tmp/hermes_watchdog.state"
# While still broken, re-alert at most this often. Silence would let a dead
# Hermes fade from memory; alerting every 15 min would get the channel muted.
RENOTIFY_SECONDS=21600   # 6h

cd "$APP_DIR" || exit 0

now=$(date +%s)
stamp=$(date -u '+%Y-%m-%d %H:%M:%SZ')

# --- ask Hermes for his own liveness, from outside the containers ------------
# 20s cap: a wedged docker exec must not pile up cron jobs.
status_json=$(timeout 20 docker compose exec -T api python -c "
import json
from hermes.sentry.heartbeat import status
print(json.dumps(status()))
" 2>/dev/null | tr -d '\r' | tail -1)

if [ -z "$status_json" ]; then
    state="unreachable"
    detail="could not reach the api container (docker down, or the app failed to start)"
else
    case "$status_json" in
        *'"ok"'*) state="ok" ;;
        *)        state="unhealthy" ;;
    esac
    detail="$status_json"
fi

# --- notify, with hysteresis so it neither spams nor goes quiet --------------
prev_state=""; prev_ts=0
if [ -f "$STATE_FILE" ]; then
    prev_state=$(cut -d' ' -f1 "$STATE_FILE" 2>/dev/null)
    prev_ts=$(cut -d' ' -f2 "$STATE_FILE" 2>/dev/null)
    [ -z "${prev_ts:-}" ] && prev_ts=0
fi

send() {
    # Token is read here and never printed.
    #
    # The response is CHECKED, not assumed. `curl -sS` exits 0 on an HTTP 401,
    # so a revoked token would have produced a log line saying we alerted about
    # an alert that never arrived — the same silent-failure class this whole
    # watchdog exists to eliminate. Telegram returns {"ok":true/false}, so that
    # is what gets asserted.
    local text="$1"
    local token chat resp
    token=$(grep -m1 '^TELEGRAM_BOT_TOKEN=' "$APP_DIR/.env" | cut -d= -f2- | tr -d '"'"'"' \r')
    chat=$(grep -m1 '^TELEGRAM_ADMIN_CHAT_ID=' "$APP_DIR/.env" | cut -d= -f2- | tr -d '"'"'"' \r')
    if [ -z "$token" ] || [ -z "$chat" ]; then
        echo "[$stamp] WARN cannot notify: telegram token/chat not found in .env"
        return 1
    fi
    resp=$(curl -sS --max-time 15 \
        -d "chat_id=${chat}" --data-urlencode "text=${text}" \
        "https://api.telegram.org/bot${token}/sendMessage" 2>&1)
    case "$resp" in
        *'"ok":true'*)
            echo "[$stamp] telegram delivered"
            return 0 ;;
        *)
            # Truncated, and the token never appears in a Telegram error body.
            echo "[$stamp] WARN telegram NOT delivered: $(echo "$resp" | head -c 160)"
            return 1 ;;
    esac
}

if [ "$state" = "ok" ]; then
    if [ "$prev_state" != "ok" ] && [ -n "$prev_state" ]; then
        send "✅ Hermes recovered — sweeps are completing again. ${detail}"
        echo "[$stamp] RECOVERED ${detail}"
    else
        echo "[$stamp] ok ${detail}"
    fi
    echo "ok $now" > "$STATE_FILE"
    exit 0
fi

age=$(( now - prev_ts ))
if [ "$prev_state" = "$state" ] && [ "$age" -lt "$RENOTIFY_SECONDS" ]; then
    echo "[$stamp] STILL ${state} (notified $(( age / 60 ))m ago, suppressed) ${detail}"
    exit 1
fi

send "🔴 HERMES IS DOWN (${state})
${detail}

Platform monitoring has stopped. Alerts you would normally receive are NOT being sent — the silence is not health.

On the box:
  docker compose ps hermes-worker celery-beat
  docker compose logs --tail=50 hermes-worker
  docker compose logs --tail=50 celery-beat | grep sentry"
echo "[$stamp] ALERTED ${state} ${detail}"
echo "$state $now" > "$STATE_FILE"
exit 1
