"""Status routes for checking task progress."""
import logging
from typing import Optional
import redis
from fastapi import APIRouter, HTTPException

from app.config import settings
from app.models import TaskStatusResponse, TaskStatus, ErrorResponse
from app.services.queue_monitor import get_queue_position

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/status", tags=["status"])


def get_task_from_redis(task_id: str) -> Optional[dict]:
    """Get task data from Redis.

    Args:
        task_id: Unique identifier for the transcription task.

    Returns:
        Task dictionary if found, None otherwise.
    """
    redis_client = redis.from_url(settings.REDIS_URL)
    task_key = f"task:{task_id}"

    task_data = redis_client.hgetall(task_key)
    if not task_data:
        return None

    # Convert bytes to strings and handle empty values
    result = {}
    for key, value in task_data.items():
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


@router.get(
    "/{task_id}",
    response_model=TaskStatusResponse,
    responses={
        404: {"model": ErrorResponse},
    }
)
async def get_task_status(task_id: str):
    """Get the status of a transcription task.

    Args:
        task_id: Unique identifier for the transcription task.

    Returns:
        TaskStatusResponse with current status and transcript if completed.

    Raises:
        HTTPException: If task is not found.
    """
    task = get_task_from_redis(task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail=f"Task not found: {task_id}"
        )

    # Parse status enum
    status_str = task.get("status", TaskStatus.PENDING.value)
    try:
        status = TaskStatus(status_str)
    except ValueError:
        status = TaskStatus.PENDING

    # Get queue position if task is still pending
    queue_position = None
    if status == TaskStatus.PENDING:
        queue_position = get_queue_position(task_id)

    return TaskStatusResponse(
        task_id=task_id,
        status=status,
        step=task.get("step"),
        transcript=task.get("transcript"),
        summary=task.get("summary"),
        output_folder=task.get("output_folder"),
        error=task.get("error"),
        source_name=task.get("source_name"),
        created_at=task.get("created_at"),
        started_at=task.get("started_at"),
        completed_at=task.get("completed_at"),
        duration_seconds=task.get("duration_seconds"),
        whisper_time_seconds=task.get("whisper_time_seconds"),
        ollama_time_seconds=task.get("ollama_time_seconds"),
        groq_tokens=task.get("groq_tokens"),
        ollama_tokens=task.get("ollama_tokens"),
        queue_position=queue_position,
    )
