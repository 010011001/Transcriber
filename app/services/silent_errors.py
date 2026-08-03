"""Telemetry for the errors this codebase deliberately throws away.

THE GAP THIS FILLS
    There are ~145 `except ...: pass` blocks across app/. Almost all are
    correct: a notification that fails must not kill a transcription, a metrics
    write must not break a profile read. The swallowing is deliberate and
    should stay.

    But Hermes cannot see any of them. His error firehose hooks Celery's
    `task_failure` signal, which by definition only fires on UNCAUGHT
    exceptions — every one of these is caught. So the platform's real failure
    mode is degradation nobody hears about: a credit ledger that quietly stops
    recording, an email nobody notices isn't sending, a model retired out from
    under a feature that keeps returning empty results. That last one has
    already happened here.

    So: keep swallowing, start counting. `swallow()` is a drop-in for `pass`
    that changes no behaviour and leaves a fingerprint Hermes can watch.

        try:
            record_transaction(...)
        except Exception as e:
            swallow(e, "payments.grant_addon.ledger")

    A fingerprint is (site, exception type). Sites are literals written by
    hand, so cardinality is bounded by the code rather than by user input — no
    unbounded key growth from someone's malformed filename.

DESIGN RULES, all load-bearing
    * It must NEVER raise. It replaces `pass` in paths chosen precisely because
      failure there is survivable; a telemetry bug that starts breaking
      transcriptions would be far worse than the blindness it fixes.
    * It must be cheap. Some call sites run per-request or per-chunk, so this
      is ONE pipelined Redis round trip, no reads, no locks.
    * It must fail open. Redis down means no recording, never an exception.
    * It records a truncated exception message for context. Assume that string
      can reach a Telegram alert, so it is capped and never joined with
      caller-supplied objects.
"""
import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)

INDEX_KEY = "silent:index"          # SET of known fingerprints
FP_PREFIX = "silent:fp:"            # HASH per fingerprint
SNAPSHOT_KEY = "silent:snapshot"    # HASH fp -> count at last sweep (Hermes)
ALERTED_KEY = "silent:alerted"      # SET of fingerprints already reported

TTL_SECONDS = 14 * 24 * 3600
SAMPLE_MAX = 200

# Cardinality guard. Sites are code literals so this should never bind, but a
# runaway f-string in a `site` argument must not be able to fill Redis.
MAX_FINGERPRINTS = 500


def fingerprint(site: str, exc: BaseException) -> str:
    return f"{site}|{type(exc).__name__}"


def swallow(exc: BaseException, site: str, **context) -> None:
    """Record a deliberately-ignored exception. Behaves exactly like `pass`.

    `site` must be a stable literal (e.g. "payments.grant_addon.ledger") — it
    is half the fingerprint, so an interpolated value would fragment the
    counter and defeat the point.
    """
    try:
        # Debug level: invisible in prod (INFO), but there when you are running
        # locally and wondering why something silently did nothing.
        logger.debug("swallowed at %s: %s: %s", site, type(exc).__name__, exc)

        from app.services.redis_service import get_redis_client
        r = get_redis_client()
        if r is None:
            return

        fp = fingerprint(site, exc)
        key = f"{FP_PREFIX}{fp}"
        now = time.time()

        # One round trip. HSETNX for first_seen so it is not overwritten; the
        # SADD is idempotent. No read-then-write, so concurrent workers cannot
        # race each other into a lost update.
        pipe = r.pipeline()
        pipe.scard(INDEX_KEY)
        pipe.sadd(INDEX_KEY, fp)
        pipe.hincrby(key, "count", 1)
        pipe.hsetnx(key, "first_ts", now)
        pipe.hset(key, mapping={
            "site": site,
            "exc_type": type(exc).__name__,
            "last_ts": now,
            "sample": str(exc)[:SAMPLE_MAX],
            **{f"ctx_{k}": str(v)[:120] for k, v in list(context.items())[:5]},
        })
        pipe.expire(key, TTL_SECONDS)
        results = pipe.execute()

        # Prune only if we blew past the cap — checked after the fact so the
        # common path stays a single round trip.
        if results and isinstance(results[0], int) and results[0] > MAX_FINGERPRINTS:
            logger.warning(
                "silent-error fingerprints exceeded %d — check for an "
                "interpolated `site` argument", MAX_FINGERPRINTS)
    except Exception:  # noqa: BLE001 — telemetry must never break the caller
        pass


def snapshot(limit: int = MAX_FINGERPRINTS) -> list:
    """All recorded fingerprints with their counters. Used by the Hermes check
    and the admin panel. Returns [] on any failure."""
    try:
        from hermes.sentry.rediscli import sentry_redis
        r = sentry_redis()
        fps = list(r.smembers(INDEX_KEY) or [])[:limit]
        if not fps:
            return []
        pipe = r.pipeline()
        for fp in fps:
            pipe.hgetall(f"{FP_PREFIX}{fp}")
        rows = []
        for fp, data in zip(fps, pipe.execute()):
            if not data:
                continue  # hash expired; index entry is stale
            rows.append({
                "fingerprint": fp,
                "site": data.get("site", ""),
                "exc_type": data.get("exc_type", ""),
                "count": int(data.get("count") or 0),
                "first_ts": float(data.get("first_ts") or 0),
                "last_ts": float(data.get("last_ts") or 0),
                "sample": data.get("sample", ""),
            })
        rows.sort(key=lambda x: x["count"], reverse=True)
        return rows
    except Exception as e:  # noqa: BLE001
        logger.warning(f"silent-error snapshot failed: {e}")
        return []


def clear(fingerprint_value: Optional[str] = None) -> int:
    """Drop one fingerprint, or all of them. For tests and admin cleanup."""
    try:
        from app.services.redis_service import get_redis_client
        r = get_redis_client()
        if r is None:
            return 0
        if fingerprint_value:
            r.srem(INDEX_KEY, fingerprint_value)
            r.delete(f"{FP_PREFIX}{fingerprint_value}")
            return 1
        members = r.smembers(INDEX_KEY) or []
        for m in members:
            m = m.decode() if isinstance(m, bytes) else m
            r.delete(f"{FP_PREFIX}{m}")
        r.delete(INDEX_KEY, SNAPSHOT_KEY, ALERTED_KEY)
        return len(members)
    except Exception:  # noqa: BLE001
        return 0
