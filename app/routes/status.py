"""Status routes for checking task progress."""
import logging
from typing import Dict
from fastapi import APIRouter, HTTPException

from app.models import TaskStatusResponse, TaskStatus, ErrorResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/status", tags=["status"])

# Reference to tasks dict (imported from transcribe module)
# This is a workaround for sharing state between route modules
_tasks_ref: Dict = {}


def set_tasks_dict(tasks: Dict) -> None:
    """Set the tasks dictionary reference."""
    global _tasks_ref
    _tasks_ref = tasks


def get_tasks_dict() -> Dict:
    """Get the tasks dictionary reference."""
    return _tasks_ref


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
    tasks = get_tasks_dict()

    if task_id not in tasks:
        raise HTTPException(
            status_code=404,
            detail=f"Task not found: {task_id}"
        )

    task = tasks[task_id]

    return TaskStatusResponse(
        task_id=task_id,
        status=task.get("status", TaskStatus.PENDING),
        step=task.get("step"),
        transcript=task.get("transcript"),
        summary=task.get("summary"),
        output_folder=task.get("output_folder"),
        error=task.get("error"),
        created_at=task.get("created_at"),
        completed_at=task.get("completed_at"),
        duration_seconds=task.get("duration_seconds"),
        tokens_used=task.get("tokens_used"),
        whisper_time_seconds=task.get("whisper_time_seconds"),
        ollama_time_seconds=task.get("ollama_time_seconds"),
    )
