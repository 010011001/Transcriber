"""Queue monitoring service.

Provides utilities for:
- Getting the current queue size (pending + processing tasks)
- Getting queue position for a specific pending task
- Cleaning up stale tasks that have been processing > 15 minutes

This module is used by:
- routes/transcribe.py: to check queue size before accepting new jobs
- routes/status.py: to return queue position for pending tasks
- Background thread: periodic stale task cleanup
"""

import logging
import os
import time
from typing import Optional

import redis

from app.config import settings
from app.celery_app import STALE_TASK_TIMEOUT_SECONDS, MAX_CONCURRENT_TASKS, QUEUE_BUFFER_SIZE, MAX_QUEUE_SIZE
from app.models import TaskStatus
from app.services.redis_service import INFLIGHT_SET_KEY

logger = logging.getLogger(__name__)

# Orphan task timeout: tasks in "processing" with no started_at older than this are orphaned
ORPHAN_TASK_TIMEOUT_SECONDS = 5 * 60  # 5 minutes

# Module-level Redis client (lazy, cached after first creation)
_redis_client: Optional[redis.Redis] = None


def get_redis_client() -> redis.Redis:
    """Get Redis client (cached per process)."""
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.from_url(settings.REDIS_URL)
    return _redis_client


def get_all_task_keys() -> list:
    """Get all task keys from Redis."""
    client = get_redis_client()
    return [k.decode('utf-8') for k in client.keys("task:*")]


def get_task_data(task_id: str) -> Optional[dict]:
    """Get raw task data from Redis hash."""
    client = get_redis_client()
    task_key = f"task:{task_id}"
    raw = client.hgetall(task_key)
    if not raw:
        return None

    result = {}
    for key, value in raw.items():
        key_str = key.decode('utf-8') if isinstance(key, bytes) else key
        value_str = value.decode('utf-8') if isinstance(value, bytes) else value
        result[key_str] = value_str
    return result


def get_queue_size() -> int:
    """Number of in-flight tasks (pending + processing).

    O(1) read of the queue:inflight set (maintained by
    redis_service.sync_inflight and periodically reconciled). Fails open —
    returns 0 on any Redis error so an infra hiccup never wrongly 503s a
    submission.
    """
    try:
        client = get_redis_client()
        return int(client.scard(INFLIGHT_SET_KEY))
    except Exception as e:
        logger.warning(f"get_queue_size scard failed, treating as empty: {e}")
        return 0


def reconcile_inflight() -> int:
    """Rebuild queue:inflight from a full task:* scan so the O(1) counter
    cannot drift (missed SREM on crash/cancel, expired keys). Returns the
    true in-flight count after reconciliation. Runs on startup and on every
    cleanup-thread tick — NOT on the submit hot path.
    """
    client = get_redis_client()
    true_ids = set()
    for key in client.scan_iter("task:*"):
        key_str = key.decode("utf-8") if isinstance(key, bytes) else key
        if ":generated:" in key_str or ":analysis" in key_str:
            continue
        task_id = key_str.split(":", 1)[1] if ":" in key_str else key_str
        status_val = client.hget(key, "status")
        if status_val is None:
            continue
        status = status_val.decode("utf-8") if isinstance(status_val, bytes) else status_val
        if status in (TaskStatus.PENDING.value, TaskStatus.PROCESSING.value):
            true_ids.add(task_id)

    pipe = client.pipeline()
    pipe.delete(INFLIGHT_SET_KEY)
    if true_ids:
        pipe.sadd(INFLIGHT_SET_KEY, *true_ids)
    pipe.execute()
    return len(true_ids)


def get_pending_task_ids() -> list:
    """Return list of pending task IDs sorted by created_at timestamp (oldest first)."""
    client = get_redis_client()
    pending = []

    for key in client.scan_iter("task:*"):
        key_str = key.decode('utf-8') if isinstance(key, bytes) else key
        if ":generated:" in key_str or ":analysis" in key_str:
            continue
        # Derive task_id from Redis key (format: "task:{uuid}")
        task_id = key_str.split(":", 1)[1] if ":" in key_str else key_str

        task_data = client.hgetall(key)
        if not task_data:
            continue
        status = None
        created_at = None

        for k, v in task_data.items():
            k_str = k.decode('utf-8') if isinstance(k, bytes) else k
            v_str = v.decode('utf-8') if isinstance(v, bytes) else v
            if k_str == "status":
                status = v_str
            elif k_str == "created_at":
                created_at = float(v_str) if v_str else 0

        if status == TaskStatus.PENDING.value:
            pending.append((task_id, created_at or 0))

    # Sort by created_at ascending (oldest first = position 1)
    pending.sort(key=lambda x: x[1])
    return [task_id for task_id, _ in pending]


def get_queue_position(task_id: str) -> Optional[int]:
    """Return the queue position for a pending task.

    Args:
        task_id: The task identifier.

    Returns:
        1-based position (1 = next to run), or None if task is not pending.
    """
    pending_ids = get_pending_task_ids()
    try:
        return pending_ids.index(task_id) + 1
    except ValueError:
        return None


def cleanup_stale_tasks() -> list:
    """Find and cancel tasks that have been processing for too long.

    A task is considered stale if:
    - Status is "processing"
    - started_at timestamp exists and is older than STALE_TASK_TIMEOUT_SECONDS

    Stale tasks are marked as "failed" so they can be retried by the client.

    Returns:
        List of stale task IDs that were cleaned up.
    """
    client = get_redis_client()
    cleaned = []
    stale_cutoff = time.time() - STALE_TASK_TIMEOUT_SECONDS
    logger.info(f"Running stale task cleanup (cutoff: {STALE_TASK_TIMEOUT_SECONDS}s, now: {time.time():.0f})")

    for key in client.scan_iter("task:*"):
        key_str = key.decode('utf-8') if isinstance(key, bytes) else key
        # Skip generated content keys and analysis keys
        if ":generated:" in key_str or ":analysis" in key_str:
            continue
        task_id = key_str.split(":", 1)[1] if ":" in key_str else key_str

        task_data = client.hgetall(key)
        if not task_data:
            continue

        status = None
        started_at = None
        created_at = None

        for k, v in task_data.items():
            k_str = k.decode('utf-8') if isinstance(k, bytes) else k
            v_str = v.decode('utf-8') if isinstance(v, bytes) else v
            if k_str == "status":
                status = v_str
            elif k_str == "started_at":
                started_at = float(v_str) if v_str else None
            elif k_str == "created_at":
                created_at = float(v_str) if v_str else None

        # Check 1: stale task — has started_at and exceeded timeout
        if status == TaskStatus.PROCESSING.value and started_at:
            if started_at < stale_cutoff:
                elapsed = time.time() - started_at
                logger.warning(f"Stale task {task_id}: processing for {elapsed:.0f}s (limit: {STALE_TASK_TIMEOUT_SECONDS}s)")
                client.hset(key, mapping={
                    "status": TaskStatus.FAILED.value,
                    "error": f"Task timed out after {STALE_TASK_TIMEOUT_SECONDS // 60} minutes (worker stalled)",
                    "completed_at": str(time.time()),
                })
                client.srem(INFLIGHT_SET_KEY, task_id)
                cleaned.append(task_id)
                logger.info(f"Cleaned up stale task: {task_id}")

        # Check 2: orphaned task — no started_at (worker crashed before recording it)
        # AND created_at is older than ORPHAN_TASK_TIMEOUT_SECONDS
        elif status == TaskStatus.PROCESSING.value and not started_at and created_at:
            orphan_cutoff = time.time() - ORPHAN_TASK_TIMEOUT_SECONDS
            if created_at < orphan_cutoff:
                elapsed = time.time() - created_at
                logger.warning(f"Orphaned task {task_id}: processing with no started_at for {elapsed:.0f}s (limit: {ORPHAN_TASK_TIMEOUT_SECONDS}s)")
                client.hset(key, mapping={
                    "status": TaskStatus.FAILED.value,
                    "error": f"Task was orphaned (worker crashed before starting). Please resubmit.",
                    "completed_at": str(time.time()),
                })
                client.srem(INFLIGHT_SET_KEY, task_id)
                cleaned.append(task_id)
                logger.info(f"Cleaned up orphaned task: {task_id}")

    if cleaned:
        logger.info(f"Stale cleanup complete: {len(cleaned)} tasks marked as failed")
    else:
        logger.debug(f"Stale cleanup complete: no stale tasks found")

    return cleaned


def is_queue_full() -> bool:
    """Return True if the queue is at or above MAX_QUEUE_SIZE.

    When the queue is full, new submissions should be rejected with 503.
    """
    return get_queue_size() >= MAX_QUEUE_SIZE


def get_queue_stats() -> dict:
    """Return queue statistics for monitoring."""
    client = get_redis_client()
    pending = 0
    processing = 0
    completed = 0
    failed = 0

    for key in client.scan_iter("task:*"):
        key_str = key.decode('utf-8') if isinstance(key, bytes) else key
        if ":generated:" in key_str or ":analysis" in key_str:
            continue
        task_data = client.hgetall(key)
        if not task_data:
            continue
        for k, v in task_data.items():
            k_str = k.decode('utf-8') if isinstance(k, bytes) else k
            if k_str == "status":
                v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                if v_str == TaskStatus.PENDING.value:
                    pending += 1
                elif v_str == TaskStatus.PROCESSING.value:
                    processing += 1
                elif v_str == TaskStatus.COMPLETED.value:
                    completed += 1
                elif v_str == TaskStatus.FAILED.value:
                    failed += 1
                break

    total = pending + processing + completed + failed

    return {
        "total_tasks": total,
        "pending": pending,
        "processing": processing,
        "completed": completed,
        "failed": failed,
        "queue_size": pending + processing,
        "max_queue_size": MAX_QUEUE_SIZE,
        "max_concurrent": MAX_CONCURRENT_TASKS,
        "stale_timeout_seconds": STALE_TASK_TIMEOUT_SECONDS,
    }


def startup_reconcile() -> int:
    """Reconcile the inflight set once, swallowing errors. Safe to call on
    process boot before serving traffic."""
    try:
        return reconcile_inflight()
    except Exception as e:
        logger.warning(f"startup_reconcile failed (non-fatal): {e}")
        return 0


def start_cleanup_thread(interval_seconds: int = 60):
    """Start a background thread that periodically cleans up stale tasks.

    Args:
        interval_seconds: How often to run cleanup (default 60s).
    """
    import threading

    def loop():
        logger.info(f"Queue monitor cleanup thread started (interval: {interval_seconds}s)")
        startup_reconcile()
        while True:
            time.sleep(interval_seconds)
            try:
                cleaned = cleanup_stale_tasks()
                if cleaned:
                    logger.info(f"Periodic cleanup: {len(cleaned)} stale tasks removed")
                reconcile_inflight()
            except Exception as e:
                logger.error(f"Error in cleanup thread: {e}")

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    logger.info("Queue monitor cleanup thread launched")
    return thread
