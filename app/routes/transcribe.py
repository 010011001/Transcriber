"""Transcription routes for URL and file upload."""
import html
import logging
import os
import re
from typing import Optional
from urllib.parse import urlparse
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, Request, Depends, BackgroundTasks
from pydantic import BaseModel, Field

from app.models import (
    ProcessRequest,
    ProcessResponse,
    TranscriptionResponse,
    VideoURLRequest,
)
from app.services.transcription_service import (
    transcribe_file as service_transcribe_file,
    transcribe_url as service_transcribe_url,
    process_transcript as service_process_transcript,
    check_concurrent_limit,
)
from app.services.user_service import (
    get_available_credits,
    get_user_profile,
    estimate_transcription_credits,
    trial_credits_available,
)
from app.services.exceptions import NotFoundError, ServiceUnavailableError
from app.middleware.auth import require_auth
from app.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/transcribe", tags=["transcription"])


def _paid_pools_available(profile: dict) -> float:
    """Non-daily pools (trial + subscription + add-on) — shown in the 402
    payloads as 'paid credits' (2026-07-16 pool model)."""
    return (
        float(profile.get("sub_credits", 0.0))
        + float(profile.get("addon_credits", 0.0))
        + trial_credits_available(profile)
    )


def _insufficient_credits_response(
    user_id: str,
    balance_profile: dict,
    estimated_minutes: float,
    *,
    notify: bool = False,
    extra_fields: Optional[dict] = None,
):
    """The shared pre-flight credit gate for all four submission endpoints
    (file upload, URL, R2 init).

    Returns a 402 JSONResponse if the user can't afford the estimate, else
    None. `notify` also drops an in-app notification (the file/URL
    endpoints do; R2 init historically didn't).
    """
    from fastapi.responses import JSONResponse

    free_credits = float(balance_profile.get("free_credits", 0.0))
    paid_available = _paid_pools_available(balance_profile)
    total_cost = estimate_transcription_credits(estimated_minutes)

    if get_available_credits(user_id) >= total_cost:
        return None

    if notify:
        try:
            from app.services.notification_service import create_notification
            create_notification(
                user_id=user_id,
                type="transcription",
                title="Transcription failed",
                message="Not enough credits. Please purchase more to continue.",
                link="/pricing",
            )
        except Exception:
            pass

    content = {
        "error": "insufficient_credits",
        "message": (
            f"Not enough credits. You have {int(free_credits)} free and "
            f"{int(paid_available)} paid credit(s) remaining. Buy more credits "
            f"or wait for your daily reset at 12:00 PM UTC."
        ),
        "credits_required": total_cost,
        "free_credits_available": int(free_credits),
        "paid_credits_available": int(paid_available),
    }
    if extra_fields:
        content.update(extra_fields)
    return JSONResponse(status_code=402, content=content)

# Allowed audio/video file extensions
ALLOWED_EXTENSIONS = {
    ".mp3", ".mp4", ".wav", ".m4a", ".webm", ".ogg", ".flac",
    ".aac", ".wma", ".mkv", ".avi", ".mov", ".opus",
}
MAX_SOURCE_NAME_LEN = 200


def _sanitize_source_name(name: Optional[str]) -> Optional[str]:
    """Strip HTML tags and limit length of source_name."""
    if not name:
        return name
    # Strip HTML tags
    clean = re.sub(r'<[^>]+>', '', name)
    # Escape remaining HTML entities
    clean = html.escape(clean)
    # Limit length
    return clean[:MAX_SOURCE_NAME_LEN]


# Trial checks live in app.services.tiers.has_active_trial — THE trial
# predicate every gate and billing path agrees with. A local copy used to sit
# here and was free to drift from it.


def _validate_file_extension(filename: str) -> None:
    """Validate file extension against allowlist."""
    if not filename:
        raise ValueError("Filename is required")
    _, ext = os.path.splitext(filename.lower())
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}")


def _validate_url_format(url: str) -> None:
    """Validate URL format AND block SSRF (private/loopback/metadata targets)."""
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"Invalid URL format: {url}")
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"URL must use http or https scheme")
    # SSRF guard: reject URLs that resolve to internal/non-public addresses.
    from app.services.url_security import validate_public_url, UnsafeURLError
    try:
        validate_public_url(url)
    except UnsafeURLError as e:
        raise ValueError(str(e))


@router.post(
    "/file",
    response_model=TranscriptionResponse,
    responses={
        413: {"detail": "File too large"},
        500: {"detail": "Processing error"},
    }
)
def transcribe_file(
    request: Request,
    file: UploadFile = File(...),
    source_name: Optional[str] = Form(None),
    user = Depends(require_auth),
):
    """Transcribe an uploaded audio or video file.

    Accepts a video or audio file upload, extracts the audio,
    transcribes it using Groq cloud Whisper, generates a summary with Ollama,
    and saves both to an output folder.

    Args:
        file: Uploaded video or audio file.
        source_name: Optional custom name for the output folder.

    Returns:
        TranscriptionResponse with task_id and pending status.
    """
    try:
        # Validate file extension
        _validate_file_extension(file.filename or "")

        # Get client IP
        client_ip = request.client.host if request.client else "Unknown"

        # Extract user ID from auth
        user_id = user["sub"]

        # Sanitize source_name
        safe_source_name = _sanitize_source_name(source_name)

        # Pre-flight Credit Check
        from fastapi.responses import JSONResponse

        file.file.seek(0, 2)
        file_size_bytes = file.file.tell()
        file.file.seek(0)
        file_size_mb = file_size_bytes / (1024 * 1024)

        balance_profile = get_user_profile(user_id)

        # Estimate duration from file size (1MB ≈ 1 min)
        estimated_minutes = max(1.0, file_size_mb)

        gate = _insufficient_credits_response(
            user_id, balance_profile, estimated_minutes, notify=True
        )
        if gate:
            return gate

        # Concurrent task limit check
        tier = balance_profile.get("subscription_tier", "free")
        try:
            check_concurrent_limit(user_id, tier)
        except ValueError as e:
            return JSONResponse(status_code=429, content={
                "error": "concurrent_limit",
                "message": str(e),
            })

        # Process file through service (streaming to disk instead of full memory read)
        result = service_transcribe_file(
            upload_file=file,
            source_name=safe_source_name,
            client_ip=client_ip,
            user_id=user_id
        )

        return TranscriptionResponse(**result)

    except ValueError as e:
        err_str = str(e)
        if "Insufficient credits" in err_str:
            raise HTTPException(status_code=402, detail=err_str)
        elif "File size exceeds" in err_str:
            raise HTTPException(status_code=413, detail=err_str)
        elif "capacity" in err_str:
            raise HTTPException(status_code=503, detail=err_str)
        else:
            raise HTTPException(status_code=400, detail=err_str)
    except Exception as e:
        err_msg = str(e)
        # Map known validation errors to 400
        if "Empty file" in err_msg or "Unsupported file" in err_msg or "Invalid" in err_msg:
            raise HTTPException(status_code=400, detail=err_msg)
        raise HTTPException(status_code=500, detail=err_msg)


@router.post(
    "/url",
    response_model=TranscriptionResponse,
    responses={
        500: {"detail": "Processing error"},
    }
)
def transcribe_url(
    api_request: VideoURLRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    user = Depends(require_auth),
):
    """Transcribe audio from a video URL.

    Downloads the video using yt-dlp, extracts the audio,
    transcribes it using Groq cloud Whisper, generates a summary with Ollama,
    and saves both to an output folder.

    Args:
        api_request: VideoURLRequest containing the video URL and optional source name.

    Returns:
        TranscriptionResponse with task_id and pending status.
    """
    try:
        # Feature flag: URL transcription can be temporarily disabled (e.g. when the
        # YouTube download path is unavailable on this host). File uploads unaffected.
        if not settings.URL_TRANSCRIPTION_ENABLED:
            raise HTTPException(status_code=503, detail=settings.URL_TRANSCRIPTION_DISABLED_MESSAGE)

        # Validate URL format
        _validate_url_format(api_request.video_url)

        # Get client IP
        client_ip = request.client.host if request.client else "Unknown"

        # Extract user ID from auth
        user_id = user["sub"]

        # Sanitize source_name
        safe_source_name = _sanitize_source_name(api_request.source_name)
        
        # Pre-flight Credit Check
        import subprocess
        from fastapi.responses import JSONResponse

        profile = get_user_profile(user_id)
        tier = profile.get("subscription_tier", "free")

        # Get video duration
        duration_seconds = 0
        try:
            res = subprocess.run(
                ["yt-dlp", "--print", "duration", api_request.video_url],
                capture_output=True, text=True, timeout=10.0
            )
            if res.returncode == 0 and res.stdout.strip().isdigit():
                duration_seconds = int(res.stdout.strip())
        except Exception:
            pass

        duration_minutes = duration_seconds / 60 if duration_seconds > 0 else 1.0

        # Get current credits
        balance_profile = get_user_profile(user_id)

        gate = _insufficient_credits_response(
            user_id, balance_profile, duration_minutes,
            notify=True, extra_fields={"duration_seconds": duration_seconds},
        )
        if gate:
            return gate

        # Concurrent task limit check
        try:
            check_concurrent_limit(user_id, tier)
        except ValueError as e:
            return JSONResponse(status_code=429, content={
                "error": "concurrent_limit",
                "message": str(e),
            })

        # Process URL through service
        result = service_transcribe_url(
            video_url=api_request.video_url,
            source_name=safe_source_name,
            client_ip=client_ip,
            user_id=user_id,
            background_tasks=background_tasks
        )

        return TranscriptionResponse(**result)

    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ServiceUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except ValueError as e:
        err_str = str(e)
        if "Insufficient credits" in err_str:
            raise HTTPException(status_code=402, detail=err_str)
        elif "busy" in err_str or "capacity" in err_str:
            raise HTTPException(status_code=503, detail=err_str)
        else:
            raise HTTPException(status_code=400, detail=err_str)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Unexpected error in /transcribe/url")
        raise HTTPException(status_code=500, detail=str(e))


@router.post(
    "/process",
    response_model=ProcessResponse,
    responses={
        500: {"detail": "Processing error"},
    }
)
def process_transcript(request: ProcessRequest, user = Depends(require_auth)):
    """Process a transcript with various actions using Ollama.

    Accepts a transcript and an action to perform on it:
    - summarise: Generate a summary
    - clean: Remove filler words and fix grammar
    - action_items: Extract action items and tasks
    - translate: Translate to a specified language

    Args:
        request: ProcessRequest containing transcript, action, and optional language.

    Returns:
        ProcessResponse with the processed result.
    """
    try:
        result_text = service_process_transcript(
            transcript=request.transcript,
            action=request.action,
            language=request.language,
            question=request.question
        )

        return ProcessResponse(result=result_text, action=request.action)

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# Separate router for outputs to keep paths clean




# ─── R2 Upload Endpoints ──────────────────────────────────────────────────────

class R2InitRequest(BaseModel):
    filename: str
    content_type: str
    content_length: int
    source_name: Optional[str] = None

class R2FinalizeRequest(BaseModel):
    task_id: str
    object_key: str


class R2FailRequest(BaseModel):
    task_id: str
    # What actually went wrong, straight from the browser. Bounded because it is
    # attacker-controllable and gets stored.
    reason: str = Field(default="", max_length=300)

@router.post("/file/r2/init")
def init_r2_upload(
    request_data: R2InitRequest,
    user: dict = Depends(require_auth),
):
    from fastapi.responses import JSONResponse
    import uuid
    from app.services.transcription_service import (
        create_task_in_redis,
        check_concurrent_limit,
    )
    from app.services.r2_service import generate_presigned_upload_url

    user_id = user["sub"]
    
    try:
        _validate_file_extension(request_data.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # File Size Check (Cap at configured R2 limit)
    max_upload_bytes = settings.R2_MAX_UPLOAD_MB * 1024 * 1024
    if request_data.content_length > max_upload_bytes:
        raise HTTPException(status_code=413, detail={
            "error": "file_too_large",
            "message": f"File exceeds the {settings.R2_MAX_UPLOAD_MB} MB limit. Please compress or trim your file before uploading."
        })

    try:
        balance_profile = get_user_profile(user_id)

        total_size_mb = request_data.content_length / (1024 * 1024)
        estimated_minutes = max(1.0, total_size_mb)

        gate = _insufficient_credits_response(user_id, balance_profile, estimated_minutes)
        if gate:
            return gate
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Credit check failed: {e}")

    tier = balance_profile.get("subscription_tier", "free")
    try:
        check_concurrent_limit(user_id, tier)
    except ValueError as e:
        return JSONResponse(status_code=429, content={
            "error": "concurrent_limit",
            "message": str(e),
        })

    task_id = str(uuid.uuid4())
    safe_source_name = _sanitize_source_name(request_data.source_name)
    create_task_in_redis(task_id, safe_source_name, user_id)

    # Record the declared size so upload_sweeper can size its patience to the
    # file instead of giving every upload the same flat 2h. A 6 MB voice memo
    # and a 900 MB screen recording are not the same wait. Advisory only — it
    # is the browser's number, and nothing is spent or served on the strength
    # of it (R2 enforces the real cap via the signed content-length).
    try:
        from app.services.redis_service import get_redis_client
        get_redis_client().hset(
            f"task:{task_id}", "upload_bytes", str(int(request_data.content_length))
        )
    except Exception as e:  # noqa: BLE001 — never fail an upload over telemetry
        logger.warning(f"could not record upload_bytes for {task_id}: {e}")

    try:
        # content_length is signed into the URL, so R2 enforces the cap itself
        # rather than trusting the number the browser sent us.
        presigned_url, object_key = generate_presigned_upload_url(
            task_id,
            request_data.filename,
            request_data.content_type,
            request_data.content_length,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to generate upload URL")

    return {
        "task_id": task_id,
        "presigned_url": presigned_url,
        "object_key": object_key,
        "expires_in": 3600
    }

@router.post("/file/r2/finalize")
def finalize_r2_upload(
    request_data: R2FinalizeRequest,
    request: Request,
    user: dict = Depends(require_auth),
):
    from app.worker.tasks import download_and_process_r2_file
    from app.services.transcription_service import _get_priority_for_user
    from app.services.redis_service import get_redis_client

    user_id = user["sub"]
    client_ip = request.client.host if request.client else "Unknown"

    r = get_redis_client()
    raw_data = r.hgetall(f"task:{request_data.task_id}")
    task_data = {
        (k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
        for k, v in raw_data.items()
    }
    if not task_data:
        raise HTTPException(status_code=404, detail="Task not found")
    if task_data.get("user_id") != user_id:
        raise HTTPException(status_code=403, detail="Not your task")

    # Verify what LANDED, not what was promised. The signed content-length already
    # caps the upload at R2, so this should never trip — which is the point: it is
    # the check that still holds if that signing is ever loosened or a URL is
    # minted some other way. Reject before a worker and the user's credits are
    # spent, and bin the object so a rejected upload cannot squat on the quota.
    from app.services.r2_service import get_object_size, delete_object

    max_upload_bytes = settings.R2_MAX_UPLOAD_MB * 1024 * 1024
    actual_size = get_object_size(request_data.object_key)
    if actual_size < 0:
        raise HTTPException(status_code=400, detail={
            "error": "upload_missing",
            "message": "The upload could not be found. Please try uploading again.",
        })
    if actual_size > max_upload_bytes:
        logger.error(
            f"R2 upload exceeded cap AFTER upload: task={request_data.task_id} "
            f"user={user_id} actual={actual_size} max={max_upload_bytes} — "
            f"the signed content-length should have prevented this"
        )
        delete_object(request_data.object_key)
        raise HTTPException(status_code=413, detail={
            "error": "file_too_large",
            "message": f"File exceeds the {settings.R2_MAX_UPLOAD_MB} MB limit. "
                       "Please compress or trim your file before uploading.",
        })

    download_and_process_r2_file.apply_async(
        args=[request_data.task_id, request_data.object_key, task_data.get("source_name", ""), client_ip, user_id],
        priority=_get_priority_for_user(user_id),
    )

    return {
        "task_id": request_data.task_id,
        "status": "pending",
    }


@router.post("/file/r2/fail")
def report_r2_upload_failure(
    request_data: R2FailRequest,
    user: dict = Depends(require_auth),
):
    """The browser telling us its direct-to-R2 upload died.

    With R2 the file goes browser -> Cloudflare, so the server never sees the
    bytes and CANNOT know the upload failed. Without this the browser told the
    user ("Transcription failed") and told us nothing: the task sat at
    pending/uploading for the Redis key's full ~7-day TTL while the person had
    already been shown a failure. Diagnosed 2026-08-05 — /r2/init existed with
    no failure counterpart at all.

    The upload_sweeper still catches whatever never reports (a genuinely closed
    tab cannot call this), but that takes 2 hours and has to guess the cause.
    This takes seconds and records what actually happened.

    Idempotent and forgiving: reporting a failure twice, or for a task that has
    already finished, is not an error worth surfacing to someone whose upload
    just broke.
    """
    from app.services.redis_service import get_redis_client, sync_inflight

    user_id = user["sub"]
    r = get_redis_client()
    key = f"task:{request_data.task_id}"
    raw = r.hgetall(key)
    task = {
        (k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
        for k, v in raw.items()
    }
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    # Same guard as finalize: a task id is a bearer token otherwise, and
    # failing someone else's upload is a cheap way to sabotage them.
    if task.get("user_id") != user_id:
        raise HTTPException(status_code=403, detail="Not your task")

    # Only an upload that never got going. Once a worker owns the task, the
    # browser's opinion is out of date and must not overwrite real progress.
    if task.get("status") != "pending" or task.get("step") != "uploading":
        return {"task_id": request_data.task_id, "status": task.get("status"), "noop": True}

    reason = (request_data.reason or "").strip() or "The upload did not complete."
    r.hset(key, mapping={"status": "failed", "step": "", "error": reason})
    sync_inflight(r, request_data.task_id, "failed")
    logger.warning(
        f"[R2] upload reported failed by the browser: task={request_data.task_id} "
        f"user={user_id} reason={reason[:160]}"
    )
    return {"task_id": request_data.task_id, "status": "failed"}
