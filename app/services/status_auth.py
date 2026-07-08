"""Ownership / watcher authorization for task-status reads.

Closes the /status/{task_id} IDOR: a task may only be read by its owner or
by an explicitly granted "watcher" — a user who submitted the same URL while
the task was still processing (in-flight dedup peer). Everyone else gets a
404 so the endpoint is not an existence oracle.

The watcher set lives at task:{id}:watchers with the same 7-day TTL as the
task hash, and is granted in exactly one place: the in-flight Redis dedup
branch of transcribe_url. Completed-URL cache hits mint a fresh per-user
task_id and never need a grant.
"""
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# Match the task:{id} hash TTL (7 days) set in create_task_in_redis.
WATCHERS_TTL_SECONDS = 604800


def _watchers_key(task_id: str) -> str:
    return f"task:{task_id}:watchers"


def grant_watcher(task_id: str, user_id: Optional[str]) -> None:
    """Authorize user_id to read /status/{task_id}.

    Called only from the in-flight URL dedup path, where user B is handed
    user A's task_id because the same canonical URL is already processing.
    """
    if not user_id:
        return
    try:
        from app.services.redis_service import get_redis_client
        r = get_redis_client()
        key = _watchers_key(task_id)
        r.sadd(key, user_id)
        r.expire(key, WATCHERS_TTL_SECONDS)
        logger.info(
            f"[StatusAuth] Watcher grant: user={user_id} task={task_id} "
            "(in-flight URL dedup)"
        )
    except Exception as exc:
        logger.warning(
            f"[StatusAuth] Failed to grant watcher user={user_id} "
            f"task={task_id}: {exc}"
        )


def authorize_task_read(task: dict, task_id: str, user_id: Optional[str]) -> Optional[str]:
    """Decide whether user_id may read this task.

    Returns "owner", "watcher", or None (deny — caller should 404).
    Tasks with no recorded user_id fail closed.
    """
    if not user_id:
        return None
    owner = task.get("user_id") or ""
    if owner and str(owner) == str(user_id):
        return "owner"
    try:
        from app.services.redis_service import get_redis_client
        r = get_redis_client()
        if r.sismember(_watchers_key(task_id), user_id):
            return "watcher"
    except Exception as exc:
        logger.warning(f"[StatusAuth] Watcher lookup failed for task={task_id}: {exc}")
    if not owner:
        logger.warning(
            f"[StatusAuth] Task {task_id} has no user_id; failing closed "
            f"for user={user_id}"
        )
    return None
