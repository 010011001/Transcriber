"""Redis service for centralized Redis operations."""
import logging
import redis
from typing import Optional, Dict, Any, List
from app.config import settings
from app.models import TaskStatus

logger = logging.getLogger(__name__)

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


def scan_tasks(pattern: str = "task:*", exclude_patterns: List[str] = None) -> List[str]:
    """Scan Redis for task keys matching pattern.

    Args:
        pattern: Redis scan pattern (default: "task:*")
        exclude_patterns: List of patterns to exclude (e.g., [":generated:", ":analysis"])

    Returns:
        List of task keys
    """
    try:
        client = get_redis_client()
        exclude_patterns = exclude_patterns or []
        keys = []

        for key in client.scan_iter(pattern):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key

            # Skip keys matching exclude patterns
            if any(exclude_pattern in key_str for exclude_pattern in exclude_patterns):
                continue

            keys.append(key_str)

        return keys
    except Exception as e:
        logger.error(f"Failed to scan tasks in Redis: {e}")
        return []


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