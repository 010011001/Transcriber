"""Public API v1 — for Basic and Pro users via API key."""
import logging
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form, BackgroundTasks
from pydantic import BaseModel
from urllib.parse import unquote
from datetime import datetime, timezone

from app.config import settings
from app.middleware.auth import require_api_key, require_auth
from app.services.transcription_service import (
    transcribe_url as service_transcribe_url,
    transcribe_file as service_transcribe_file,
    extract_video_id,
)
from app.services.supabase_storage_service import check_url_cache
from app.services.redis_service import get_task
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["api-v1"])


def _clean_transcript(raw: str) -> str:
    """Strip timestamps from stored transcript and return plain text.
    
    Transcripts are stored as JSON: [{"start":0,"end":2,"text":"Hello"}, ...]
    This extracts just the text portions and joins them with spaces.
    Falls back to returning the raw string if it's not valid JSON.
    """
    if not raw:
        return ""
    import json
    try:
        segments = json.loads(raw)
        if isinstance(segments, list):
            return " ".join(seg["text"].strip() for seg in segments if seg.get("text"))
    except (json.JSONDecodeError, TypeError, KeyError):
        pass
    return raw


# ── Request / Response Models ─────────────────────────────────

class TranscribeUrlRequest(BaseModel):
    url: str
    source_name: Optional[str] = None


class TranscribeResponse(BaseModel):
    """Returned after a successful transcription."""
    transcript: Optional[str] = None
    source_name: Optional[str] = None
    duration_seconds: Optional[float] = None
    task_id: Optional[str] = None
    status: Optional[str] = None
    estimated_seconds: Optional[int] = None


class HistoryItem(BaseModel):
    """One row in the history listing — title only."""
    source_name: str
    created_at: str


class HistoryDetailResponse(BaseModel):
    """Full transcript for a specific history entry."""
    source_name: str
    transcript: str
    source_type: Optional[str] = None
    source_url: Optional[str] = None
    created_at: Optional[str] = None
    duration_seconds: Optional[float] = None


# ── 1. Transcribe URL ─────────────────────────────────────────

@router.post("/transcribe/url", response_model=TranscribeResponse)
async def api_transcribe_url(
    body: TranscribeUrlRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    user=Depends(require_api_key),
):
    """
    Submit a YouTube or video URL for transcription.

    - Cache hit: returns transcript immediately (status: completed).
    - Cache miss: queues job, returns task_id + estimated_seconds for polling.
    """
    # Feature flag: URL transcription can be temporarily disabled (file uploads unaffected).
    if not settings.URL_TRANSCRIPTION_ENABLED:
        raise HTTPException(status_code=503, detail=settings.URL_TRANSCRIPTION_DISABLED_MESSAGE)

    from urllib.parse import urlparse
    parsed = urlparse(body.url)
    if not parsed.scheme or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Invalid URL format")

    # ── Step 1: Check global cache ─────────────────────────────────────────
    try:
        canonical_id = extract_video_id(body.url)
        cached = check_url_cache(canonical_id)
    except Exception:
        canonical_id = None
        cached = None

    if cached:
        # Transcript already exists — return immediately, no polling needed
        dur = cached.get("duration_seconds")
        return TranscribeResponse(
            status="completed",
            transcript=_clean_transcript(cached.get("transcript", "")),
            source_name=cached.get("source_name") or None,
            duration_seconds=float(dur) if dur else None,
        )

    # ── Step 2: Cache miss — fetch metadata + queue job ───────────────────
    duration_seconds = None
    source_name = body.source_name or None

    try:
        import yt_dlp
        with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}) as ydl:
            info = ydl.extract_info(body.url, download=False)
            duration_seconds = info.get("duration")
            if not source_name:
                source_name = info.get("title") or None
    except Exception:
        pass  # metadata fetch failed — queue anyway, estimated_seconds will be None

    # Calculate estimated processing time (Groq Whisper ≈ 10x realtime)
    estimated_seconds = None
    if duration_seconds:
        estimated_seconds = max(15, int(duration_seconds * 0.1))

    user_id = user["sub"]
    from app.services.user_service import get_user_profile
    from app.services.transcription_service import check_concurrent_limit

    profile = get_user_profile(user_id)
    tier = profile.get("subscription_tier", "free")
    try:
        check_concurrent_limit(user_id, tier)
    except ValueError as e:
        raise HTTPException(status_code=429, detail=str(e))

    try:
        result = service_transcribe_url(
            video_url=body.url,
            source_name=source_name,
            client_ip=request.client.host if request.client else "api",
            user_id=user["sub"],
            via_api=True,
            background_tasks=background_tasks,
        )
        task_id = result["task_id"]
    except ValueError as e:
        raise HTTPException(status_code=402, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    return TranscribeResponse(
        status="processing",
        task_id=task_id,
        source_name=source_name,
        duration_seconds=float(duration_seconds) if duration_seconds else None,
        estimated_seconds=estimated_seconds,
    )


# ── 2. Transcribe File ────────────────────────────────────────

@router.post("/transcribe/file", response_model=TranscribeResponse)
async def api_transcribe_file(
    request: Request,
    file: UploadFile = File(...),
    source_name: Optional[str] = Form(None),
    user=Depends(require_api_key),
):
    """
    Upload an audio or video file for transcription.
    Waits for the transcription to complete and returns the transcript.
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
    for _ in range(120):  # 120 × 5s = 600s
        await asyncio.sleep(5)
        task = get_task(task_id)
        if not task:
            continue
        status = task.get("status", "pending")
        if status == "completed":
            dur = task.get("duration_seconds")
            return TranscribeResponse(
                transcript=_clean_transcript(task.get("transcript", "")),
                source_name=task.get("source_name") or None,
                duration_seconds=float(dur) if dur is not None else None,
            )
        if status == "failed":
            raise HTTPException(
                status_code=500,
                detail=task.get("error", "Transcription failed"),
            )

    raise HTTPException(status_code=504, detail="Transcription timed out after 10 minutes")


# ── 3. Get Task Status ─────────────────────────────────────────────────────

@router.get("/status/{task_id}")
async def api_get_status(
    task_id: str,
    user=Depends(require_api_key),
):
    """
    Poll the status of a transcription task submitted via the API.
    Returns status, and transcript/source_name/duration when completed.
    """
    from app.routes.status import _get_task_from_supabase

    task = get_task(task_id)
    if task is None:
        task = _get_task_from_supabase(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")

    status = task.get("status", "pending")
    if status == "completed":
        dur = task.get("duration_seconds")
        return {
            "task_id": task_id,
            "status": "completed",
            "transcript": _clean_transcript(task.get("transcript", "")),
            "source_name": task.get("source_name") or None,
            "duration_seconds": float(dur) if dur is not None else None,
        }
    if status == "failed":
        return {
            "task_id": task_id,
            "status": "failed",
            "error": task.get("error", "Transcription failed"),
        }
    return {
        "task_id": task_id,
        "status": status,
    }


# ── 4. Transcript History (titles only) ───────────────────────

@router.get("/transcribe/history")
async def api_transcribe_history(
    user=Depends(require_api_key),
    limit: int = 50,
):
    """
    Get transcription history — titles and dates only.
    Returns the last N transcriptions ordered by newest first.
    """
    if limit > 100:
        limit = 100

    client = get_supabase_client()
    result = client.table("transcriptions").select(
        "source_name, created_at"
    ).eq("user_id", user["sub"]).order(
        "created_at", desc=True
    ).limit(limit).execute()

    items = []
    for row in (result.data or []):
        name = row.get("source_name")
        if name:
            items.append({
                "source_name": name,
                "created_at": str(row.get("created_at", "")),
            })

    return {
        "titles": items,
        "count": len(items),
    }


# ── 4. Get transcript by title ────────────────────────────────

@router.get("/transcribe/history/{title:path}", response_model=HistoryDetailResponse)
async def api_transcribe_history_detail(
    title: str,
    user=Depends(require_api_key),
):
    """
    Get the full transcript for a specific title from history.
    The title should match the source_name exactly (URL-encoded if needed).
    If multiple transcripts share the same title, the most recent is returned.
    """
    decoded_title = unquote(title)

    client = get_supabase_client()
    result = client.table("transcriptions").select(
        "source_name, transcript, source_type, source_url, "
        "created_at, duration_seconds"
    ).eq("user_id", user["sub"]).eq(
        "source_name", decoded_title
    ).order(
        "created_at", desc=True
    ).limit(1).execute()

    if not result.data:
        raise HTTPException(
            status_code=404,
            detail=f"No transcript found with title: {decoded_title}",
        )

    row = result.data[0]
    return HistoryDetailResponse(
        source_name=row["source_name"],
        transcript=_clean_transcript(row.get("transcript", "")),
        source_type=row.get("source_type"),
        source_url=row.get("source_url"),
        created_at=str(row.get("created_at", "")),
        duration_seconds=float(row["duration_seconds"]) if row.get("duration_seconds") else None,
    )


# ── 5. Webhook Settings ───────────────────────────────────────

@router.get("/settings/webhook")
def get_webhook_settings(user=Depends(require_auth)):
    """Get current webhook configuration for the authenticated user."""
    from app.services.supabase_client import get_supabase_client
    user_id = user["sub"]
    client = get_supabase_client()

    result = client.table("user_webhooks").select(
        "webhook_url, webhook_transcript_enabled, webhook_live_enabled"
    ).eq("user_id", user_id).limit(1).execute()

    if not result.data:
        raise HTTPException(status_code=404, detail="Profile not found")

    data = result.data[0]
    return {
        "webhook_url": data.get("webhook_url") or "",
        "webhook_transcript_enabled": data.get("webhook_transcript_enabled", False),
        "webhook_live_enabled": data.get("webhook_live_enabled", False),
    }


@router.post("/settings/webhook")
def update_webhook_settings(
    body: dict,
    user=Depends(require_auth),
):
    """
    Update webhook configuration.

    Body fields (all optional):
        webhook_url: str — must be https:// URL or empty string to clear
        webhook_transcript_enabled: bool
        webhook_live_enabled: bool
    """
    from app.services.supabase_client import get_supabase_client
    user_id = user["sub"]
    client = get_supabase_client()

    update_data = {}

    if "webhook_url" in body:
        url = body["webhook_url"].strip()
        if url and not url.startswith("https://"):
            raise HTTPException(
                status_code=400,
                detail="webhook_url must start with https://"
            )
        update_data["webhook_url"] = url or None

    if "webhook_transcript_enabled" in body:
        update_data["webhook_transcript_enabled"] = bool(body["webhook_transcript_enabled"])

    if "webhook_live_enabled" in body:
        update_data["webhook_live_enabled"] = bool(body["webhook_live_enabled"])

    if not update_data:
        raise HTTPException(status_code=400, detail="No valid fields provided")

    # Fetch existing to ensure we have all fields for upsert
    existing = client.table("user_webhooks").select("*").eq("user_id", user_id).limit(1).execute()
    current = existing.data[0] if existing.data else {}

    webhook_url = update_data.get("webhook_url", current.get("webhook_url"))
    transcript_enabled = update_data.get("webhook_transcript_enabled", current.get("webhook_transcript_enabled", False))
    live_enabled = update_data.get("webhook_live_enabled", current.get("webhook_live_enabled", False))

    client.table("user_webhooks").upsert({
        "user_id": user_id,
        "webhook_url": webhook_url,
        "webhook_transcript_enabled": transcript_enabled,
        "webhook_live_enabled": live_enabled,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }, on_conflict="user_id").execute()

    return {"status": "updated", **update_data}
