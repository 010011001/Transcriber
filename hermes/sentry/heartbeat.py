"""Hermes's proof of life — the dead-man's switch.

THE PROBLEM THIS SOLVES
    Hermes watches everything else and nothing watched Hermes. He runs in a
    single container and thinks with a model on Ollama Cloud — the same
    provider that has silently retired a model out from under this app before.
    If either dies, the alerts just stop, and a monitoring system that has gone
    quiet looks EXACTLY like a platform with nothing wrong. Every check we add
    increases how much we trust a component that could not report its own death.

    So: the sweep publishes a beat only when it completes a FULL pass, and
    /health/hermes turns "no recent beat" into a failing HTTP status that
    something outside this machine can watch. It has to be outside — a watcher
    on the same box dies with the box.

WHAT COUNTS AS ALIVE
    A beat is written at the END of run_sweep(), so it means "a whole sweep
    finished", not merely "the process started". A sweep that raises halfway
    leaves the previous beat to go stale, which is the behaviour we want:
    a half-broken Hermes is a dead Hermes for these purposes.

DELIBERATE KILL SWITCH
    sentry.enabled=false is reported as a FAILURE too, not as health. Turning
    monitoring off does not make the system monitored — and an operator who
    forgets they disabled it is exactly who this is for. It is meant to nag.
"""
import json
import logging
import time

from app.config import settings

logger = logging.getLogger(__name__)

BEAT_KEY = "sentry:heartbeat"
# Outlives any plausible staleness window so a stopped Hermes leaves the stale
# beat visible (with its real age) rather than vanishing into "never ran".
BEAT_TTL_SECONDS = 7 * 24 * 3600

# Set by scripts/deploy.sh for the duration of a restart ripple. Honoured here
# so a routine deploy does not trip the switch.
DEPLOY_FLAG_KEY = "sentry:deploy_in_progress"


def beat(checks_run: int = 0, enabled: bool = True) -> None:
    """Publish proof that a full sweep just completed. Never raises."""
    payload = {"ts": time.time(), "checks_run": checks_run, "enabled": enabled}
    try:
        from hermes.sentry.rediscli import sentry_redis
        sentry_redis().set(BEAT_KEY, json.dumps(payload), ex=BEAT_TTL_SECONDS)
    except Exception as e:  # noqa: BLE001 — liveness must never break the sweep
        logger.warning(f"heartbeat write failed: {e}")

    # Outbound ping to an external watchdog (healthchecks.io / Cronitor / …).
    # Only on a real sweep: pinging while monitoring is disabled would tell the
    # external watchdog everything is fine when nothing is being checked.
    #
    # This is the RIGHT dead-man's switch, and it is the one that was never
    # switched on. The GitHub Actions probe that stood in for it shares a budget
    # with CI and deploys; on 2026-08-06 that budget ran out and every workflow
    # in the repo — including the watchdog — began failing before it started a
    # single step. No runner, no step, no alert. It failed into silence, which
    # is the one behaviour a dead-man's switch may not have.
    #
    # A push needs no inbound path, costs nothing, and cannot be switched off by
    # someone else's billing page. The outcome is RECORDED so that a ping which
    # is failing, or a URL that was never configured, becomes a visible incident
    # rather than a log line nobody reads — see _external_heartbeat in checks.py.
    url = (settings.HERMES_HEARTBEAT_URL or "").strip()
    if not url:
        _note_ping("unconfigured")
        return
    if not enabled:
        return
    try:
        import httpx
        response = httpx.get(url, timeout=10)
        _note_ping("ok" if response.status_code < 400 else f"http_{response.status_code}")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"external heartbeat ping failed: {e}")
        _note_ping(f"error: {type(e).__name__}")


PING_KEY = "sentry:external_ping"
PING_TTL_SECONDS = 7 * 24 * 3600


def _note_ping(result: str) -> None:
    """Record how the last outbound ping went. Never raises."""
    try:
        from hermes.sentry.rediscli import sentry_redis
        sentry_redis().set(
            PING_KEY, json.dumps({"ts": time.time(), "result": result}),
            ex=PING_TTL_SECONDS)
    except Exception as e:  # noqa: BLE001 — liveness must never break the sweep
        logger.warning(f"external ping bookkeeping failed: {e}")


def ping_status() -> dict:
    """The last outbound ping's outcome, for the check that watches the watcher.

    {"result": "never"} means the sweep has not reached the ping yet — a fresh
    process, not a fault.
    """
    try:
        from hermes.sentry.rediscli import sentry_redis
        raw = sentry_redis().get(PING_KEY)
        if not raw:
            return {"result": "never", "age_seconds": None}
        st = json.loads(raw)
        return {"result": st.get("result") or "never",
                "age_seconds": max(0, int(time.time() - float(st.get("ts") or 0)))}
    except Exception as e:  # noqa: BLE001
        logger.warning(f"external ping read failed: {e}")
        return {"result": "unknown", "age_seconds": None}


def _deploy_in_progress() -> bool:
    try:
        from hermes.sentry.rediscli import sentry_redis
        return bool(sentry_redis().get(DEPLOY_FLAG_KEY))
    except Exception:
        return False


def status() -> dict:
    """Liveness for /health/hermes.

    Returns {"status": ..., "age_seconds": ...}. Deliberately says nothing
    else: the endpoint is unauthenticated so an external watcher can reach it
    without secrets, and monitoring internals are not something to advertise.
    """
    try:
        from hermes.sentry.rediscli import sentry_redis
        raw = sentry_redis().get(BEAT_KEY)
    except Exception as e:
        logger.warning(f"heartbeat read failed: {e}")
        # Redis unreachable — we genuinely cannot vouch for Hermes.
        return {"status": "unknown", "age_seconds": None}

    if not raw:
        return {"status": "unknown", "age_seconds": None}

    try:
        st = json.loads(raw)
        age = max(0, int(time.time() - float(st.get("ts") or 0)))
    except (TypeError, ValueError):
        return {"status": "unknown", "age_seconds": None}

    if not st.get("enabled", True):
        return {"status": "monitoring_disabled", "age_seconds": age}
    if age > settings.HERMES_HEARTBEAT_MAX_AGE_SEC and not _deploy_in_progress():
        return {"status": "stale", "age_seconds": age}
    return {"status": "ok", "age_seconds": age}


def is_healthy(st: dict) -> bool:
    return st.get("status") == "ok"
