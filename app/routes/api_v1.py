"""Public API v1 — for Basic and Pro users via API key."""
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from pydantic import BaseModel

from app.middleware.auth import require_api_key
from app.services.transcription_service import (
    transcribe_url as service_transcribe_url,
    transcribe_file as service_transcribe_file,
)
from app.services.redis_service import get_task
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["api-v1"])


class TranscribeUrlRequest(BaseModel):
    url: str
    source_name: Optional[str] = None


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str
    transcript: Optional[str] = None
    source_name: Optional[str] = None
    duration_seconds: Optional[float] = None
    error: Optional[str] = None
    via: str = "api"


@router.post("/transcribe/url", response_model=TaskStatusResponse)
async def api_transcribe_url(
    body: TranscribeUrlRequest,
    request: Request,
    user=Depends(require_api_key),
):
    """
    Submit a YouTube or video URL for transcription.
    Waits for the transcription to complete and returns the full result.
    Credits consumed: 1 per 10 minutes (free) or 30 minutes (paid).
    Timeout: 10 minutes.
    """
    import asyncio

    from urllib.parse import urlparse
    parsed = urlparse(body.url)
    if not parsed.scheme or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Invalid URL format")

    try:
        result = service_transcribe_url(
            video_url=body.url,
            source_name=body.source_name,
            client_ip=request.client.host if request.client else "api",
            user_id=user["sub"],
            via_api=True,
        )
        task_id = result["task_id"]
    except ValueError as e:
        raise HTTPException(status_code=402, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    # Poll until completed or failed (max 10 minutes)
    for _ in range(120):  # 120 × 5s = 600s = 10 min
        await asyncio.sleep(5)
        task = get_task(task_id)
        if not task:
            continue
        status = task.get("status", "pending")
        if status == "completed":
            return TaskStatusResponse(
                task_id=task_id,
                status="completed",
                transcript=task.get("transcript") or None,
                source_name=task.get("source_name") or None,
                duration_seconds=float(task.get("duration_seconds", 0)) or None,
                via="api",
            )
        if status == "failed":
            raise HTTPException(status_code=500, detail=task.get("error", "Transcription failed"))

    raise HTTPException(status_code=504, detail="Transcription timed out after 10 minutes")


@router.post("/transcribe/file", response_model=TaskStatusResponse)
async def api_transcribe_file(
    request: Request,
    file: UploadFile = File(...),
    source_name: Optional[str] = Form(None),
    user=Depends(require_api_key),
):
    """
    Upload an audio or video file for transcription.
    Waits for the transcription to complete and returns the full result.
    Timeout: 10 minutes.
    """
    import asyncio

    try:
        result = service_transcribe_file(
            upload_file=file,
            source_name=source_name,
            client_ip=request.client.host if request.client else "api",
            user_id=user["sub"],
            via_api=True,
        )
        task_id = result["task_id"]
    except ValueError as e:
        raise HTTPException(status_code=402, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    # Poll until completed or failed (max 10 minutes)
    for _ in range(120):  # 120 × 5s = 600s = 10 min
        await asyncio.sleep(5)
        task = get_task(task_id)
        if not task:
            continue
        status = task.get("status", "pending")
        if status == "completed":
            return TaskStatusResponse(
                task_id=task_id,
                status="completed",
                transcript=task.get("transcript") or None,
                source_name=task.get("source_name") or None,
                duration_seconds=float(task.get("duration_seconds", 0)) or None,
                via="api",
            )
        if status == "failed":
            raise HTTPException(status_code=500, detail=task.get("error", "Transcription failed"))

    raise HTTPException(status_code=504, detail="Transcription timed out after 10 minutes")


@router.get("/transcribe/status/{task_id}", response_model=TaskStatusResponse)
async def api_transcribe_status(
    task_id: str,
    user=Depends(require_api_key),
):
    """
    Poll transcription status.
    Status values: pending → processing → completed | failed
    Transcript is included when status = completed.
    """
    task = get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    # Security — users can only check their own tasks
    task_user_id = task.get("user_id")
    if task_user_id and task_user_id != user["sub"]:
        raise HTTPException(status_code=403, detail="Access denied")

    return TaskStatusResponse(
        task_id=task_id,
        status=task.get("status", "unknown"),
        transcript=task.get("transcript") or None,
        source_name=task.get("source_name") or None,
        duration_seconds=float(task.get("duration_seconds", 0)) or None,
        error=task.get("error") or None,
        via="api",
    )


@router.get("/transcribe/history")
async def api_transcribe_history(
    user=Depends(require_api_key),
    limit: int = 20,
):
    """
    Get transcription history for this API key's user.
    Returns last N transcriptions ordered by date descending.
    """
    if limit > 100:
        limit = 100

    client = get_supabase_client()
    result = client.table("transcriptions").select(
        "task_id, source_name, source_type, source_url, "
        "content_type, status, created_at"
    ).eq("user_id", user["sub"]).order(
        "created_at", desc=True
    ).limit(limit).execute()

    return {
        "transcriptions": result.data or [],
        "count": len(result.data or []),
    }
