"""Task repository for Redis interactions."""
import json
import logging
import redis
import re
from datetime import date
from typing import Optional, Dict, Any

from app.config import settings
from app.services.exceptions import NotFoundError, ProcessingError

logger = logging.getLogger(__name__)


def _decode(value: Any) -> Any:
    """Helper to decode bytes to string."""
    return value.decode('utf-8') if isinstance(value, bytes) else value


def _task_key(task_id: str) -> str:
    """Helper to generate task Redis key."""
    return f"task:{task_id}"


def _get_redis_client():
    """Get Redis client instance."""
    return redis.from_url(settings.REDIS_URL)


def get_task_transcript(task_id: str) -> Optional[str]:
    """Retrieve transcript from Redis task hash."""
    client = _get_redis_client()
    key = _task_key(task_id)
    transcript = client.hget(key, "transcript")
    if transcript:
        return _decode(transcript)
    return None


def save_generated_content(task_id: str, action_type: str, content: str) -> str:
    """Save generated content to Redis and return output path."""
    client = _get_redis_client()
    key = _task_key(task_id)
    generated_key = f"{key}:generated:{action_type}"

    # Store generated content in Redis
    client.set(generated_key, content)
    client.expire(generated_key, 604800)  # 7 days

    # Inline get task source name logic
    source_name = _decode(client.hget(key, "source_name"))

    # Also update task hash with output path
    source_name_str = source_name or "transcription"
    safe_source = re.sub(r"[^a-z0-9_-]", "", source_name_str.lower().replace(" ", "_"))[:50] or "unnamed"
    today = date.today().isoformat()
    output_path = f"{settings.OUTPUT_DIR}/{today}_{safe_source}/{action_type}.txt"

    client.hset(key, f"generated_{action_type}_path", output_path)
    return output_path


def save_analysis(task_id: str, result_json: str) -> None:
    """Save analysis result to Redis."""
    client = _get_redis_client()
    analysis_key = f"{_task_key(task_id)}:analysis"
    client.set(analysis_key, result_json)
    client.expire(analysis_key, 604800)  # 7 days


def get_analysis(task_id: str) -> Dict[str, Any]:
    """Retrieve previously stored analysis result for a task.

    Args:
        task_id: Task ID to get analysis for

    Returns:
        Dictionary with analysis result
    """
    client = _get_redis_client()
    analysis_key = f"{_task_key(task_id)}:analysis"

    content = client.get(analysis_key)
    if not content:
        raise NotFoundError(f"No analysis found for task {task_id}")

    content_str = _decode(content)

    try:
        data = json.loads(content_str)
        return data
    except (json.JSONDecodeError, ValueError) as e:
        logger.error(f"Failed to parse analysis JSON for task {task_id}: {e}")
        raise ProcessingError("Analysis data corrupted")


def get_generated_content(task_id: str, action_type: str) -> Dict[str, Any]:
    """Retrieve previously generated content for a task.

    Args:
        task_id: Task ID to get content for
        action_type: Action type to retrieve

    Returns:
        Dictionary with generated content
    """
    client = _get_redis_client()
    key = _task_key(task_id)
    generated_key = f"{key}:generated:{action_type}"

    content = client.get(generated_key)
    if not content:
        raise NotFoundError(f"No {action_type} content found for task {task_id}")

    client.expire(generated_key, 604800)
    content_str = _decode(content)

    output_path = client.hget(key, f"generated_{action_type}_path")
    output_path_str = _decode(output_path) if output_path else None

    return {
        "task_id": task_id,
        "action_type": action_type,
        "content": content_str,
        "output_path": output_path_str,
    }
