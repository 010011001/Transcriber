"""Write off uploads that were started and never finished.

A task row is created the moment the browser BEGINS uploading, so a closed tab,
a dropped connection or an abandoned chunked upload strands it: the file never
arrives, no worker ever picks it up, and the task sits at
status='pending' / step='uploading' until the Redis key expires about a week
later.

Two things went wrong with that, both observed on production 2026-08-05 from a
single abandoned screen recording:

  * the OWNER of the upload saw a job that would never finish and never fail —
    just a permanent spinner, with nothing to retry and nothing to explain it.
  * Hermes paged `stuck_pending_tasks` at HIGH every 30 minutes for as long as
    the key lived, which for one abandoned file is roughly 330 alerts. That is
    the alert-fatigue pattern that makes a real pipeline stall invisible.

So: after STRANDED_UPLOAD_TIMEOUT_SEC the task is marked failed with a message
the person can act on, and it leaves the inflight set so the queue accounting
is honest again.

Deliberately conservative — a 20 GB upload on a bad connection is legitimately
slow, and failing somebody's real upload is much worse than leaving a stale row
a little longer. Only tasks that have NEVER progressed past 'uploading' are
touched; anything a worker has picked up is left entirely alone.
"""
import logging
import time
from typing import List

logger = logging.getLogger(__name__)

# Deliberately does NOT guess the cause. The first draft said "the connection
# dropped or the tab was closed", and the very first real case it swept was
# neither — the tab stayed open and R2 rejected the transfer. The browser now
# reports the real reason via /transcribe/file/r2/fail within seconds, so
# anything reaching this sweeper is a case where NOBODY could report, and
# inventing a cause there would just be a plausible-sounding guess.
STRANDED_MESSAGE = (
    "Upload didn't finish — the file never finished uploading, so there was "
    "nothing to transcribe. Please try again."
)


# How patient to be, as a function of how big the upload claimed to be.
#
# A flat timeout is wrong in both directions. "Sale Force.mp4" (2026-08-24) sat
# on a spinner for the full 2h before anyone was told it had died — and at the
# other end, 2h is not actually enough for a 1 GB file on a genuinely bad line
# (1 GB at 64 KB/s is ~4.5h), so the "deliberately conservative" flat value was
# quietly the aggressive one for the largest uploads it allows.
#
# ASSUMED_FLOOR_BPS is a pessimistic connection, not a typical one: the point
# is to be slower than almost every real uploader, so the estimate errs toward
# waiting. Doubling it again on top is the safety margin.
#
# Being early is now recoverable anyway: /r2/finalize does not look at task
# status, so an upload that lands after being written off still processes
# normally (verified 2026-08-25). That is what makes a 15-minute floor safe
# where it would not have been otherwise.
STRANDED_MIN_SEC = 15 * 60          # floor — a small file has no excuse
STRANDED_MAX_SEC = 6 * 3600         # ceiling — covers 1 GB at 64 KB/s
ASSUMED_FLOOR_BPS = 64 * 1024       # 64 KB/s ≈ 0.5 Mbit, a bad mobile line
SAFETY_FACTOR = 2


def _decode(value) -> str:
    return value.decode("utf-8") if isinstance(value, bytes) else (value or "")


def timeout_for_upload(upload_bytes, default_timeout: int) -> int:
    """Seconds to wait before writing off an upload of this declared size.

    Falls back to `default_timeout` whenever the size is missing or unusable —
    tasks created before this field existed, or a browser that sent nonsense.
    """
    try:
        size = int(upload_bytes)
    except (TypeError, ValueError):
        return default_timeout
    if size <= 0:
        return default_timeout

    estimate = (size / ASSUMED_FLOOR_BPS) * SAFETY_FACTOR
    return int(max(STRANDED_MIN_SEC, min(STRANDED_MAX_SEC, estimate)))


def sweep_stranded_uploads() -> List[str]:
    """Fail tasks stranded mid-upload. Returns the task ids written off."""
    from app.config import settings
    from app.services.redis_service import get_redis_client, sync_inflight

    timeout = settings.STRANDED_UPLOAD_TIMEOUT_SEC
    swept: List[str] = []
    now = time.time()

    try:
        client = get_redis_client()
    except Exception as e:  # noqa: BLE001 — a sweeper must never take the beat down
        logger.warning(f"[UploadSweeper] no redis: {e}")
        return swept

    try:
        for raw_key in client.scan_iter(match="task:*", count=300):
            key = _decode(raw_key)
            try:
                data = client.hgetall(raw_key) or {}
                fields = {_decode(k): _decode(v) for k, v in data.items()}

                # ONLY a task that never got past uploading. A task a worker has
                # in hand is somebody else's problem to time out.
                if fields.get("status") != "pending" or fields.get("step") != "uploading":
                    continue

                created = float(fields.get("created_at") or 0)
                task_timeout = timeout_for_upload(fields.get("upload_bytes"), timeout)
                if not created or (now - created) < task_timeout:
                    continue

                task_id = key.split(":", 1)[-1]
                client.hset(raw_key, mapping={
                    "status": "failed",
                    "step": "",
                    "error": STRANDED_MESSAGE,
                })
                sync_inflight(client, task_id, "failed")
                swept.append(task_id)
                logger.warning(
                    "[UploadSweeper] wrote off stranded upload %s (%.1fh old, "
                    "declared %s, waited %.0fmin, %s)",
                    task_id, (now - created) / 3600,
                    f"{int(fields['upload_bytes']) / 1024 / 1024:.0f}MB"
                    if fields.get("upload_bytes", "").isdigit() else "size unknown",
                    task_timeout / 60,
                    fields.get("source_name", "")[:60],
                )
            except Exception as e:  # noqa: BLE001 — one bad row must not stop the sweep
                logger.warning(f"[UploadSweeper] skipped {key}: {e}")
                continue
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[UploadSweeper] scan failed: {e}")

    if swept:
        logger.info(f"[UploadSweeper] wrote off {len(swept)} stranded upload(s)")
    return swept
