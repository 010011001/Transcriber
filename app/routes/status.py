"""Status routes for checking task progress."""
import logging
from typing import Optional
from fastapi import APIRouter, HTTPException, Depends

from app.models import TaskStatusResponse, TaskStatus, ErrorResponse
from app.services.queue_monitor import get_queue_position
from app.services.redis_service import get_task
from app.middleware.auth import require_auth

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/status", tags=["status"])


@router.get(
    "/{task_id}",
    response_model=TaskStatusResponse,
    responses={
        404: {"model": ErrorResponse},
    }
)
async def get_task_status(task_id: str, user = Depends(require_auth)):
    """Get the status of a transcription task.

    Args:
        task_id: Unique identifier for the transcription task.

    Returns:
        TaskStatusResponse with current status and transcript if completed.

    Raises:
        HTTPException: If task is not found.
    """
    task = get_task(task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail=f"Task not found: {task_id}"
        )

    # Check ownership - user must own this task
    task_user_id = task.get("user_id", "")
    if not task_user_id or task_user_id != user["sub"]:
        raise HTTPException(status_code=403, detail="Access denied")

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

    # Parse updated balance if present
    import json
    updated_balance_raw = task.get("updated_balance")
    updated_balance = None
    if updated_balance_raw:
        try:
            updated_balance = json.loads(updated_balance_raw)
        except Exception as e:
            logger.error(f"Failed to parse updated_balance for task {task_id}: {e}")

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
        updated_balance=updated_balance,
    )
