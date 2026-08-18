"""Cross-process request budgets for provider API keys.

WHY THIS EXISTS
---------------
GroqKeyPool and OllamaKeyPool enforced their per-key rate limits with plain
instance attributes guarded by a `threading.Lock`. A threading lock coordinates
threads inside ONE process, and we do not run one process:

    docker-compose.yml  api      uvicorn --workers 4        -> 4 processes
    docker-compose.yml  worker-1..8  celery, one container each -> 8 processes

That is 12 independent GroqKeyPool singletons, each with its own counters, each
believing it owns the whole budget. GROQ_RPM_LIMIT=18 exists to stay under
Groq's hard ~20/min per key; twelve copies of it permit ~216/min. GROQ_RPD_LIMIT
=1900 (hard limit ~2000) permits ~22,800. The caps were not protecting anything
— we were relying on the provider's 429s and our own cooldowns instead. The
in-memory counters also reset to zero on every deploy.

This is the same defect assemblyai_key_pool.py was rewritten to fix in
2026-07-26; its docstring describes it exactly ("a per-process singleton means
FOUR independent counters ... the real per-key ceiling was 4x the intended
one"). That fix stayed local to AssemblyAI because its binding constraint is
concurrent streams; the RPM pools were left on the old design. The arithmetic
error is identical either way, so this module gives them the shared counter.

CLAIM-THEN-VERIFY, NO LUA
-------------------------
INCR every window in one pipeline, then check the returned values against their
limits; if any window came back over, DECR them all back and report failure.
Redis serializes each pipeline, so two processes racing for the last slot see
different post-increment values and exactly one wins. EVAL is avoided on
purpose: fakeredis has no Lua without `lupa`, and a limiter the test suite
cannot execute is not one worth trusting (same reasoning as the AAI pool).

FAIL-OPEN
---------
Every function returns None when Redis is unreachable so the caller falls back
to its in-memory counters. A Redis hiccup must never stop all transcription;
over-subscription during an outage is the deliberate trade.
"""
import logging
from datetime import datetime, timezone
from typing import Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

# (redis key suffix, limit, ttl seconds). TTL is generously longer than the
# window so a bucket cannot expire while it is still the current one.
Window = Tuple[str, int, int]


def _client():
    from app.services.redis_service import get_redis_client
    return get_redis_client()


def minute_and_day_windows(rpm: int, rpd: int, now: Optional[datetime] = None) -> Sequence[Window]:
    """The standard (per-minute, per-day) pair, bucketed by wall clock.

    Wall-clock buckets rather than sliding windows: every process must agree on
    which bucket it is incrementing, and "the minute named 2026-08-18T14:03" is
    something they can agree on without coordinating.
    """
    now = now or datetime.now(timezone.utc)
    return (
        (f"min:{now.strftime('%Y%m%dT%H%M')}", rpm, 120),
        (f"day:{now.strftime('%Y%m%d')}", rpd, 172800),
    )


def claim(base: str, windows: Sequence[Window]) -> Optional[bool]:
    """Claim one request against every window under `base`.

    Returns True if claimed, False if any window is exhausted (nothing is left
    consumed), or None if Redis is unavailable.
    """
    try:
        client = _client()
        pipe = client.pipeline()
        for suffix, _limit, ttl in windows:
            key = f"{base}:{suffix}"
            pipe.incr(key)
            pipe.expire(key, ttl)
        results = pipe.execute()
    except Exception as e:
        logger.debug(f"[rate_budget] claim degraded to in-memory for {base}: {e}")
        return None

    # results alternate INCR, EXPIRE — the counts are the even indices.
    counts = results[0::2]
    over = any(
        count is not None and count > limit
        for count, (_s, limit, _t) in zip(counts, windows)
    )
    if not over:
        return True

    try:  # back the whole claim out; a partial claim would leak budget
        pipe = client.pipeline()
        for suffix, _limit, _ttl in windows:
            pipe.decr(f"{base}:{suffix}")
        pipe.execute()
    except Exception as e:
        # The keys carry a TTL, so a failed rollback self-corrects within the
        # window. Worth knowing about because until then the key looks busier
        # than it is.
        logger.warning(f"[rate_budget] could not roll back claim for {base}: {e}")
    return False


def usage(base: str, windows: Sequence[Window]) -> Optional[Sequence[int]]:
    """Current count for each window (for status/monitoring), or None."""
    try:
        client = _client()
        vals = client.mget([f"{base}:{s}" for s, _l, _t in windows])
    except Exception:
        return None

    out = []
    for v in vals:
        if v is None:
            out.append(0)
            continue
        if isinstance(v, bytes):
            v = v.decode("utf-8", "ignore")
        try:
            out.append(int(v))
        except (TypeError, ValueError):
            out.append(0)
    return out


def set_cooldown(base: str, seconds: float) -> None:
    """Cool a key for EVERY process, not just this one.

    A key that worker 2 knows is rate-limited must be known-bad to workers
    1, 3 and 4 as well, or they keep hammering it until each discovers the
    429 independently.
    """
    try:
        _client().set(f"{base}:cooldown", "1", ex=max(1, int(seconds)))
    except Exception:
        pass  # local cooldown still applies in the caller


def is_cooling(base: str) -> Optional[bool]:
    """True if another process has cooled this key. None if Redis is down."""
    try:
        return bool(_client().exists(f"{base}:cooldown"))
    except Exception:
        return None
