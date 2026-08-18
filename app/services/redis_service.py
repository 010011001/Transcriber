"""Redis service for centralized Redis operations."""
import logging
import time
from contextlib import contextmanager

import redis
from typing import Optional, Dict, Any, List
from app.config import settings
from app.models import TaskStatus

logger = logging.getLogger(__name__)


@contextmanager
def redis_lock(
    key: str,
    ttl: int = 10,
    retries: int = 50,
    interval: float = 0.1,
    fail_open: bool = False,
    busy_message: str = "System busy. Please try again.",
):
    """SET-NX spin lock — the acquire/retry/finally-delete ritual that used
    to be copy-pasted at every serialized section.

    fail_open=False (money paths): raises ServiceUnavailableError when the
    lock can't be acquired OR Redis is unreachable — never proceed unlocked
    where a double-spend is possible.
    fail_open=True (nice-to-have paths, e.g. preview counters): yields even
    without the lock; the caller accepts the small race over blocking a user.
    fail_open="outage": fail CLOSED on lock contention (another holder =
    real concurrent work) but OPEN on a Redis outage (infrastructure hiccup
    shouldn't block the feature).

    Yields True if the lock is genuinely held, False on a fail-open pass.
    """
    from app.services.exceptions import ServiceUnavailableError

    import uuid

    client = None
    acquired = False
    outage = False
    # Ownership token. The lock USED to be released with a bare delete(key),
    # which deletes whoever holds it now — not necessarily us. If our critical
    # section outran `ttl` the lock had already expired and been re-acquired by
    # someone else, and our finally-block then unlocked THEM, putting two
    # writers inside a section whose whole job is to admit one. Releasing only
    # our own token makes an over-run lose the lock (safe) instead of stealing
    # someone else's (a double-spend).
    token = uuid.uuid4().hex
    try:
        client = get_redis_client()
        for _ in range(retries):
            if client.set(key, token, nx=True, ex=ttl):
                acquired = True
                break
            time.sleep(interval)
    except Exception:
        outage = True
        if fail_open is False:
            raise ServiceUnavailableError(busy_message)

    if not acquired and not outage and fail_open is not True:
        # Contention: somebody genuinely holds the lock.
        raise ServiceUnavailableError(busy_message)

    try:
        yield acquired
    finally:
        if client is not None and acquired:
            _release(client, key, token)


def _release(client, key: str, token: str) -> None:
    """Compare-and-delete: drop `key` only while it still holds OUR token.

    WATCH/MULTI/EXEC rather than a Lua script on purpose — fakeredis has no Lua
    without `lupa`, and a release path the test suite cannot execute is not a
    release path worth trusting (same reasoning as assemblyai_key_pool).
    """
    try:
        with client.pipeline() as pipe:
            while True:
                try:
                    pipe.watch(key)
                    current = pipe.get(key)
                    if isinstance(current, bytes):
                        current = current.decode("utf-8", "ignore")
                    if current != token:
                        pipe.unwatch()
                        return  # expired, or already someone else's — leave it
                    pipe.multi()
                    pipe.delete(key)
                    pipe.execute()
                    return
                except redis.WatchError:
                    continue  # changed under us; re-read and re-decide
    except Exception:
        pass  # TTL will clear it

# Singleton Redis client instance
_redis_client: Optional[redis.Redis] = None

# Set of task IDs currently pending or processing — the O(1) source of truth
# for queue depth (replaces scanning every task:* hash). Kept in step by
# sync_inflight() below and periodically reconciled by queue_monitor.
INFLIGHT_SET_KEY = "queue:inflight"
_INFLIGHT_STATUSES = {TaskStatus.PENDING.value, TaskStatus.PROCESSING.value}


def sync_inflight(client, task_id: str, status) -> None:
    """Keep the queue:inflight set in step with a task's status.

    Idempotent (SADD/SREM are no-ops on repeat) and fail-open — set
    bookkeeping must never break a real task. PENDING/PROCESSING => member;
    any other non-empty status (completed/failed) => removed.
    """
    if not status:
        return
    try:
        if status in _INFLIGHT_STATUSES:
            client.sadd(INFLIGHT_SET_KEY, task_id)
        else:
            client.srem(INFLIGHT_SET_KEY, task_id)
    except Exception:
        pass


def get_redis_client() -> redis.Redis:
    """Get singleton Redis client instance."""
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.from_url(settings.REDIS_URL)
        logger.info("Initialized Redis client singleton")
    return _redis_client


# ── Per-user task index ────────────────────────────────────────────────
# user_tasks:{user_id} is a set of the user's task ids, maintained at every
# task-hash creation point (file/URL via create_task_in_redis, live and
# voice_ai transcript mirrors). It makes per-user queries (concurrency
# check, profile stats, recent transcriptions) O(own tasks) instead of a
# full task:* keyspace SCAN. Mirrors the queue:inflight pattern above:
# idempotent, fail-open, TTL-bounded.

USER_TASKS_PREFIX = "user_tasks:"
_USER_TASKS_TTL = 604800  # 7 days — matches the task:{id} hash TTL


def register_user_task(client, user_id: Optional[str], task_id: str) -> None:
    """Add a task to its owner's index set (no-op without a user_id).

    Fail-open: index bookkeeping must never break task creation. The set's
    TTL is refreshed on every add, so an active user's index outlives every
    task hash inside it; a stale member (hash expired first) is pruned
    lazily by iter_user_task_hashes.
    """
    if not user_id:
        return
    try:
        key = f"{USER_TASKS_PREFIX}{user_id}"
        client.sadd(key, task_id)
        client.expire(key, _USER_TASKS_TTL)
    except Exception:
        pass


def _decode_hash(raw: Dict) -> Dict[str, str]:
    """Shallow bytes→str decode of a Redis hash."""
    fields = {}
    for k, v in raw.items():
        k_str = k.decode() if isinstance(k, bytes) else k
        v_str = v.decode() if isinstance(v, bytes) else v
        fields[k_str] = v_str
    return fields


def iter_task_hashes(match: str = "task:*", count: int = 200):
    """Yield (task_id, fields) for every top-level task hash.

    The one shared SCAN loop for global consumers (admin stats, queue
    monitor, dashboards). Skips :generated:/:analysis sub-keys, tolerates
    non-hash keys, and decodes bytes — the boilerplate that used to be
    copy-pasted at every call site.
    """
    client = get_redis_client()
    for key in client.scan_iter(match=match, count=count):
        key_str = key.decode() if isinstance(key, bytes) else key
        # Skip sub-keys and Celery-internal keys ("@" never appears in a
        # real task id — they're uuids).
        if ":generated:" in key_str or ":analysis" in key_str or "@" in key_str:
            continue
        try:
            raw = client.hgetall(key_str)
        except redis.exceptions.ResponseError:
            continue  # non-hash key under the task: prefix
        if not raw:
            continue
        yield key_str.split("task:", 1)[-1], _decode_hash(raw)


def iter_user_task_hashes(user_id: str):
    """Yield (task_id, fields) for ONE user via the user_tasks index.

    O(own tasks). Self-heals: members whose task hash has expired are
    removed from the set as they're encountered. If the user has NO index
    set at all (account predates the index deploy), falls back to one full
    scan and backfills the set so the next call takes the fast path.
    """
    client = get_redis_client()
    key = f"{USER_TASKS_PREFIX}{user_id}"

    if not client.exists(key):
        # Backfill path (pre-index accounts): one legacy scan, then index.
        found = False
        for task_id, fields in iter_task_hashes():
            if fields.get("user_id") == user_id:
                found = True
                register_user_task(client, user_id, task_id)
                yield task_id, fields
        if not found:
            # Leave a short-lived empty marker so repeat calls for taskless
            # users don't re-scan the world. (SADD of a sentinel would show
            # up as a task id; an empty set can't exist in Redis, so we use
            # a placeholder member that iter below prunes naturally.)
            try:
                client.sadd(key, "__none__")
                client.expire(key, 3600)
            except Exception:
                pass
        return

    members = client.smembers(key)
    for member in members:
        task_id = member.decode() if isinstance(member, bytes) else member
        if task_id == "__none__":
            continue
        try:
            raw = client.hgetall(f"task:{task_id}")
        except redis.exceptions.ResponseError:
            raw = None
        if not raw:
            # Task hash expired (or placeholder) — prune the index member.
            try:
                client.srem(key, member)
            except Exception:
                pass
            continue
        yield task_id, _decode_hash(raw)


def get_task(task_id: str) -> Optional[Dict[str, Any]]:
    """Get task data from Redis.

    Args:
        task_id: Unique task identifier

    Returns:
        Task data dictionary or None if not found
    """
    try:
        client = get_redis_client()
        task_key = f"task:{task_id}"
        raw_data = client.hgetall(task_key)

        if not raw_data:
            return None

        # Convert bytes to strings and handle empty values
        result = {}
        for key, value in raw_data.items():
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key
            value_str = value.decode('utf-8') if isinstance(value, bytes) else value
            # Convert empty strings to None for optional fields
            if value_str == "" or value_str == "None":
                result[key_str] = None
            elif key_str in ("groq_tokens", "ollama_tokens"):
                result[key_str] = int(value_str) if value_str else 0
            elif key_str in ("duration_seconds", "whisper_time_seconds", "ollama_time_seconds"):
                result[key_str] = float(value_str) if value_str else None
            elif key_str in ("created_at", "started_at", "completed_at"):
                result[key_str] = float(value_str) if value_str else None
            else:
                result[key_str] = value_str

        return result
    except Exception as e:
        logger.error(f"Failed to get task {task_id} from Redis: {e}")
        return None


def update_task(
    task_id: str,
    status: Optional[str] = None,
    step: Optional[str] = None,
    transcript: Optional[str] = None,
    summary: Optional[str] = None,
    output_folder: Optional[str] = None,
    error: Optional[str] = None,
    duration_seconds: Optional[float] = None,
    groq_tokens: Optional[int] = None,
    ollama_tokens: Optional[int] = None,
    worker: Optional[str] = None,
    source_name: Optional[str] = None,
    completed_at: Optional[float] = None,
) -> bool:
    """Update task status in Redis.

    Args:
        task_id: Unique task identifier
        status: Task status (pending, processing, completed, failed)
        step: Current processing step
        transcript: Transcription result
        summary: Summary result
        output_folder: Path to output folder
        error: Error message if failed
        duration_seconds: Total processing time
        groq_tokens: Tokens used by Groq
        ollama_tokens: Tokens used by Ollama
        worker: Worker name handling this task
        source_name: Source name (filename or video title)
        completed_at: Completion timestamp

    Returns:
        True if successful, False otherwise
    """
    try:
        client = get_redis_client()
        task_key = f"task:{task_id}"

        # Build update dict
        update_data = {}
        if status is not None:
            update_data["status"] = status
        if step is not None:
            update_data["step"] = step or ""
        if transcript is not None:
            update_data["transcript"] = transcript or ""
        if summary is not None:
            update_data["summary"] = summary or ""
        if output_folder is not None:
            update_data["output_folder"] = output_folder or ""
        if error is not None:
            update_data["error"] = error or ""
        if duration_seconds is not None:
            update_data["duration_seconds"] = str(duration_seconds) if duration_seconds else ""
        if groq_tokens is not None:
            update_data["groq_tokens"] = str(groq_tokens) if groq_tokens is not None else "0"
        if ollama_tokens is not None:
            update_data["ollama_tokens"] = str(ollama_tokens) if ollama_tokens is not None else "0"
        if worker is not None:
            update_data["worker"] = worker
        if source_name is not None:
            update_data["source_name"] = source_name
        if completed_at is not None:
            update_data["completed_at"] = str(completed_at)

        # Use hset for hash operations
        if update_data:
            client.hset(task_key, mapping=update_data)

        # Set expiry to 7 days
        client.expire(task_key, 604800)
        sync_inflight(client, task_id, status)
        logger.info(f"Updated task {task_id} in Redis with {len(update_data)} fields")
        return True

    except Exception as e:
        logger.error(f"Failed to update task {task_id} in Redis: {e}")
        return False


def initialize_task(task_id: str, source_name: Optional[str] = None) -> bool:
    """Initialize a new task in Redis storage.

    Args:
        task_id: Unique task identifier
        source_name: Optional source name for the task

    Returns:
        True if successful, False otherwise
    """
    import time
    from datetime import datetime, timezone
    from app.models import TaskStatus

    try:
        client = get_redis_client()
        task_key = f"task:{task_id}"

        client.hset(task_key, mapping={
            "status": TaskStatus.PENDING.value,
            "step": "uploading",
            "transcript": "",
            "summary": "",
            "output_folder": "",
            "error": "",
            "created_at": str(datetime.now(timezone.utc).timestamp()),
            "completed_at": "",
            "duration_seconds": "",
            "groq_tokens": "0",
            "ollama_tokens": "0",
            "source_name": source_name or "",
        })
        # Set expiry to 7 days
        client.expire(task_key, 604800)
        sync_inflight(client, task_id, TaskStatus.PENDING.value)
        logger.info(f"Initialized task {task_id} in Redis")
        return True

    except Exception as e:
        logger.error(f"Failed to initialize task {task_id} in Redis: {e}")
        return False