"""Status routes for checking task progress."""
import logging
from typing import Optional
from fastapi import APIRouter, HTTPException, Depends

from app.models import TaskStatusResponse, TaskStatus, ErrorResponse
from app.services.redis_service import get_task
from app.middleware.auth import require_auth

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/status", tags=["status"])


def _get_task_from_supabase(task_id: str) -> Optional[dict]:
    """Fallback: look up a completed transcription from Supabase by task_id.

    Returns a task-dict shaped like the Redis hash, or None if not found.
    """
    try:
        from app.services.supabase_client import get_supabase_client
        supabase = get_supabase_client()
        response = (
            supabase.table("transcriptions")
            .select(
                "id, task_id, user_id, title, source_name, source_type, "
                "transcript, status, duration_seconds, groq_tokens, "
                "created_at, completed_at, coach_mode, coach_qa"
            )
            .eq("task_id", task_id)
            .limit(1)
            .execute()
        )
        if not response.data:
            return None
        row = response.data[0]

        # Normalise timestamps to epoch floats so the rest of the handler
        # works without changes.
        def _ts(val):
            if not val:
                return None
            try:
                from datetime import datetime, timezone
                dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
                return dt.timestamp()
            except Exception:
                return None

        return {
            "user_id": str(row.get("user_id", "")),
            "status": row.get("status") or "completed",
            "step": None,
            "transcript": row.get("transcript"),
            "summary": row.get("summary"),
            "output_folder": None,
            "error": None,
            "source_name": row.get("source_name") or row.get("title"),
            "source_type": row.get("source_type"),
            "coach_mode": row.get("coach_mode"),
            "coach_qa": row.get("coach_qa") or [],
            "created_at": _ts(row.get("created_at")),
            "started_at": None,
            "completed_at": _ts(row.get("completed_at")),
            "duration_seconds": row.get("duration_seconds"),
            "whisper_time_seconds": None,
            "ollama_time_seconds": None,
            "groq_tokens": row.get("groq_tokens") or 0,
            "ollama_tokens": 0,
            "updated_balance": None,
        }
    except Exception as exc:
        logger.warning(f"Supabase fallback failed for task {task_id}: {exc}")
        return None


@router.get(
    "/{task_id}",
    response_model=TaskStatusResponse,
    responses={
        404: {"model": ErrorResponse},
    }
)
async def get_task_status(task_id: str, user = Depends(require_auth)):
    """Get the status of a transcription task.

    Checks Redis first (live / recent tasks). If not found there, falls back
    to Supabase so that older completed transcripts remain viewable after the
    7-day Redis TTL has elapsed.

    Args:
        task_id: Unique identifier for the transcription task.

    Returns:
        TaskStatusResponse with current status and transcript if completed.

    Raises:
        HTTPException: If task is not found in either store.
    """
    task = get_task(task_id)

    # ── Supabase fallback when Redis key has expired ──────────────────────
    if task is None:
        task = _get_task_from_supabase(task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail=f"Task not found: {task_id}"
        )

    # IDOR guard: only the owner or an explicitly granted dedup watcher may
    # read a task. Deny is a 404 (identical to "no such task") so the
    # endpoint cannot be used to probe which task_ids exist.
    from app.services.status_auth import authorize_task_read
    role = authorize_task_read(task, task_id, user.get("sub"))
    if role is None:
        raise HTTPException(
            status_code=404,
            detail=f"Task not found: {task_id}"
        )
    is_watcher = role == "watcher"

    # Parse status enum
    status_str = task.get("status", TaskStatus.PENDING.value)
    try:
        status = TaskStatus(status_str)
    except ValueError:
        status = TaskStatus.PENDING

    # Queue position is no longer surfaced to clients (the UI shows a generic
    # "server busy" message keyed off status == pending). Kept as None so the
    # response model is unchanged.
    queue_position = None

    # Parse updated balance if present
    import json
    updated_balance_raw = None if is_watcher else task.get("updated_balance")
    updated_balance = None
    if updated_balance_raw:
        try:
            updated_balance = json.loads(updated_balance_raw)
        except Exception as e:
            logger.error(f"Failed to parse updated_balance for task {task_id}: {e}")

    # coach_qa may be a list (Supabase fallback dict) or a JSON string
    # (Redis hash). Normalise to a list; never fail the status check over it.
    coach_qa_raw = task.get("coach_qa")
    coach_qa = []
    if isinstance(coach_qa_raw, list):
        coach_qa = coach_qa_raw
    elif isinstance(coach_qa_raw, str) and coach_qa_raw.strip():
        try:
            coach_qa = json.loads(coach_qa_raw)
        except Exception:
            coach_qa = []

    return TaskStatusResponse(
        task_id=task_id,
        status=status,
        step=task.get("step"),
        transcript=task.get("transcript"),
        summary=task.get("summary"),
        output_folder=None if is_watcher else task.get("output_folder"),
        error=("Transcription failed" if task.get("error") else None) if is_watcher else task.get("error"),
        source_name=task.get("source_name"),
        source_type=task.get("source_type"),
        coach_mode=task.get("coach_mode"),
        coach_qa=coach_qa,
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
