"""Transcription routes for URL and file upload."""
import html
import logging
import os
import re
import time
from typing import Optional
from urllib.parse import urlparse
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, Request, Depends, BackgroundTasks
from pydantic import BaseModel

from app.models import (
    ProcessAction,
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
)
from app.services.exceptions import NotFoundError, ServiceUnavailableError
from app.middleware.auth import require_auth
from app.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/transcribe", tags=["transcription"])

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


def _sanitize_upload_filename(name: Optional[str]) -> str:
    """Reduce a user-supplied filename to a safe basename for path construction.

    Strips any directory components (defeats ../ path traversal) and keeps only a
    conservative character set. Used for chunked uploads where the filename is
    later joined into a filesystem path (see finalize). Mirrors the os.path.basename
    hardening already applied to the direct /file upload path.
    """
    base = os.path.basename(name or "")
    # Drop anything that isn't alphanumeric, dot, dash, underscore or space.
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base)
    base = base.strip(". ") or "upload"
    return base[:200]


def _is_trial_active(profile: dict) -> bool:
    from datetime import datetime, timezone
    trial_ends_at = profile.get("trial_ends_at")
    if not trial_ends_at:
        return False
    try:
        trial_dt = datetime.fromisoformat(
            str(trial_ends_at).replace("Z", "+00:00")
        )
        return datetime.now(timezone.utc) < trial_dt
    except Exception:
        return False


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
        import math
        from fastapi.responses import JSONResponse

        file.file.seek(0, 2)
        file_size_bytes = file.file.tell()
        file.file.seek(0)
        file_size_mb = file_size_bytes / (1024 * 1024)

        balance_profile = get_user_profile(user_id)
        free_credits = float(balance_profile.get("free_credits", 0.0))
        basic_credits = float(balance_profile.get("basic_credits", 0.0))
        pro_credits = float(balance_profile.get("pro_credits", 0.0))

        # Estimate duration from file size (1MB ≈ 1 min)
        estimated_minutes = max(1.0, file_size_mb)

        total_cost = estimate_transcription_credits(
            estimated_minutes, free_credits, basic_credits, pro_credits
        )
        paid_available = basic_credits + pro_credits

        if get_available_credits(user_id) < total_cost:
            # Send notification for insufficient credits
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
            return JSONResponse(status_code=402, content={
                "error": "insufficient_credits",
                "message": f"Not enough credits. You have {int(free_credits)} free and {int(paid_available)} paid credit(s) remaining. Buy more credits or wait for your daily reset at 12:00 PM UTC.",
                "credits_required": total_cost,
                "free_credits_available": int(free_credits),
                "paid_credits_available": int(paid_available),
            })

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
        import math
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
        free_credits = float(balance_profile.get("free_credits", 0.0))
        basic_credits = float(balance_profile.get("basic_credits", 0.0))
        pro_credits = float(balance_profile.get("pro_credits", 0.0))

        total_cost = estimate_transcription_credits(
            duration_minutes, free_credits, basic_credits, pro_credits
        )
        paid_available = basic_credits + pro_credits

        if get_available_credits(user_id) < total_cost:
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
            return JSONResponse(status_code=402, content={
                "error": "insufficient_credits",
                "message": f"Not enough credits. You have {int(free_credits)} free and {int(paid_available)} paid credit(s) remaining. Buy more credits or wait for your daily reset at 12:00 PM UTC.",
                "credits_required": total_cost,
                "free_credits_available": int(free_credits),
                "paid_credits_available": int(paid_available),
                "duration_seconds": duration_seconds,
            })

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
        free_credits   = float(balance_profile.get("free_credits",  0.0))
        basic_credits  = float(balance_profile.get("basic_credits", 0.0))
        pro_credits    = float(balance_profile.get("pro_credits",   0.0))
        paid_available = basic_credits + pro_credits

        total_size_mb = request_data.content_length / (1024 * 1024)
        estimated_minutes = max(1.0, total_size_mb)

        total_cost = estimate_transcription_credits(
            estimated_minutes, free_credits, basic_credits, pro_credits
        )

        if get_available_credits(user_id) < total_cost:
            return JSONResponse(status_code=402, content={
                "error": "insufficient_credits",
                "message": f"Not enough credits. You have {int(free_credits)} free and {int(paid_available)} paid credit(s) remaining.",
            })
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

    try:
        presigned_url, object_key = generate_presigned_upload_url(
            task_id, request_data.filename, request_data.content_type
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
    from app.models import TaskStatus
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

    download_and_process_r2_file.apply_async(
        args=[request_data.task_id, request_data.object_key, task_data.get("source_name", ""), client_ip, user_id],
        priority=_get_priority_for_user(user_id),
    )

    return {
        "task_id": request_data.task_id,
        "status": "pending",
    }


# ─── Chunked Upload Endpoints ─────────────────────────────────────────────────
#
# These four endpoints implement a resumable chunked upload flow for files that
# exceed Cloudflare's 100MB single-request limit. They are deliberately additive:
# the existing /file endpoint is untouched and continues to serve files ≤ threshold.
#
# Flow:
#   1. POST /file/chunk/init        → reserve task_id, create Redis session
#   2. POST /file/chunk/{sid}       → append each chunk to a .tmp file on disk
#   3. POST /file/chunk/{sid}/finalize → rename .tmp, fire process_file_task
#   4. DELETE /file/chunk/{sid}     → cancel and clean up mid-upload
#
# Once finalize fires process_file_task, the pipeline is 100% identical to the
# existing /file flow — no Celery worker changes required.


@router.post("/file/chunk/init")
def init_chunked_upload(
    request: Request,
    filename: str = Form(...),
    total_size: int = Form(...),
    total_chunks: int = Form(...),
    source_name: Optional[str] = Form(None),
    user: dict = Depends(require_auth),
):
    """Start a chunked upload session for a large file.

    Creates a Redis session that tracks which chunks have been received and
    pre-allocates the task_id used throughout the pipeline.

    Returns:
        session_id: Opaque token used for subsequent chunk POSTs.
        task_id:    The task UUID; the client can poll /status/{task_id}
                    immediately — it will show 'pending/uploading' until
                    finalize submits it to Celery.
        chunk_size_limit_mb: Hard per-chunk limit enforced by the server.
        large_file_threshold_mb: The threshold the frontend should use to
                    decide whether to invoke this chunked path.
    """
    from fastapi.responses import JSONResponse
    import uuid
    from app.services.chunk_upload_service import create_session
    from app.services.transcription_service import (
        create_task_in_redis,
        check_concurrent_limit,
        _get_priority_for_user,
    )

    user_id = user["sub"]

    # 1. Validate file extension, then reduce to a safe basename. The sanitized
    #    name is what gets stored in the session and later joined into the final
    #    filesystem path at finalize — this closes the path-traversal vector.
    try:
        _validate_file_extension(filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    filename = _sanitize_upload_filename(filename)

    # 2. Validate basic sanity on chunk plan
    if total_chunks < 1 or total_chunks > 10000:
        raise HTTPException(status_code=400, detail="total_chunks must be between 1 and 10000.")
    if total_size < 1:
        raise HTTPException(status_code=400, detail="total_size must be positive.")

    # 3. Pre-flight credit check.
    #    total_size is unbounded here (no MAX_FILE_SIZE_BYTES check — the ceiling
    #    is server disk space). We use the same 1MB≈1min heuristic as /file so
    #    that the credit check is consistent.  For large video files this will
    #    over-estimate (video container > audio duration), which is intentional —
    #    better to reject early than let a worker run out of credits mid-job.
    #    Actual billing uses the real FFmpeg-measured duration, same as today.
    try:
        balance_profile = get_user_profile(user_id)
        free_credits   = float(balance_profile.get("free_credits",  0.0))
        basic_credits  = float(balance_profile.get("basic_credits", 0.0))
        pro_credits    = float(balance_profile.get("pro_credits",   0.0))
        paid_available = basic_credits + pro_credits

        total_size_mb       = total_size / (1024 * 1024)
        estimated_minutes   = max(1.0, total_size_mb)   # 1MB ≈ 1 min (same as /file)

        total_cost = estimate_transcription_credits(
            estimated_minutes, free_credits, basic_credits, pro_credits
        )

        if get_available_credits(user_id) < total_cost:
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
            return JSONResponse(status_code=402, content={
                "error": "insufficient_credits",
                "message": (
                    f"Not enough credits. You have {int(free_credits)} free and "
                    f"{int(paid_available)} paid credit(s) remaining."
                ),
                "credits_required": total_cost,
                "free_credits_available": int(free_credits),
                "paid_credits_available": int(paid_available),
            })
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Credit check failed: {e}")

    # 4. Concurrent task limit check (same tiers as /file)
    tier = balance_profile.get("subscription_tier", "free")
    try:
        check_concurrent_limit(user_id, tier)
    except ValueError as e:
        return JSONResponse(status_code=429, content={
            "error": "concurrent_limit",
            "message": str(e),
        })

    # 5. Reserve task_id and create Redis task hash (status=pending/uploading).
    #    This is the same call the existing /file endpoint makes.
    task_id = str(uuid.uuid4())
    safe_source_name = _sanitize_source_name(source_name)
    create_task_in_redis(task_id, safe_source_name, user_id)

    # 6. Create chunk session in Redis
    session_id = create_session(
        user_id=user_id,
        task_id=task_id,
        filename=filename,
        total_size=total_size,
        total_chunks=total_chunks,
        source_name=safe_source_name,
    )

    logger.info(
        f"[ChunkUpload] Init: session={session_id} task={task_id} "
        f"user={user_id} file={filename} size={total_size} chunks={total_chunks}"
    )

    return {
        "session_id": session_id,
        "task_id": task_id,
        "chunk_size_limit_mb": settings.MAX_CHUNK_SIZE_MB,
        "large_file_threshold_mb": settings.LARGE_FILE_THRESHOLD_MB,
    }


@router.post("/file/chunk/{session_id}")
def upload_chunk(
    session_id: str,
    chunk_index: int = Form(...),
    chunk: UploadFile = File(...),
    user: dict = Depends(require_auth),
):
    """Receive one chunk of a chunked upload and append it to the temp file.

    Idempotent: if chunk_index is already recorded as received (e.g. a retry
    after a lost response), the chunk bytes are NOT re-appended to disk and
    the same success response is returned immediately. This makes frontend
    retry-with-backoff safe.

    Args:
        session_id: Returned by /file/chunk/init.
        chunk_index: Zero-based index of this chunk.
        chunk: Binary file field containing the chunk bytes.
    """
    import shutil
    from app.services.chunk_upload_service import (
        get_session,
        get_received_indexes,
        record_chunk_received,
    )

    user_id = user["sub"]

    # 1. Load session — 404 if expired or never created
    session = get_session(session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Upload session not found or expired. Please start a new upload."
        )

    # 2. Verify ownership
    if session.get("user_id") != user_id:
        raise HTTPException(status_code=403, detail="Not your upload session.")

    # 3. Validate chunk_index range
    total_chunks = int(session["total_chunks"])
    if chunk_index < 0 or chunk_index >= total_chunks:
        raise HTTPException(
            status_code=400,
            detail=f"chunk_index {chunk_index} is out of range (0–{total_chunks - 1})."
        )

    # 4. Idempotency: if this chunk was already received, skip all I/O
    received = get_received_indexes(session)
    if chunk_index in received:
        logger.info(
            f"[ChunkUpload] Duplicate chunk {chunk_index} for session {session_id} — "
            f"returning cached success (no disk write)."
        )
        return {
            "received": chunk_index,
            "chunks_received": len(received),
            "total_chunks": total_chunks,
        }

    # 5. Validate chunk size (only for non-duplicate chunks)
    try:
        chunk.file.seek(0, 2)
        chunk_size = chunk.file.tell()
        chunk.file.seek(0)
    except Exception:
        chunk_size = 0

    if chunk_size > settings.MAX_CHUNK_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=(
                f"Chunk {chunk_index} is {chunk_size / (1024**2):.1f}MB, "
                f"which exceeds the {settings.MAX_CHUNK_SIZE_MB}MB per-chunk limit."
            ),
        )
    if chunk_size == 0:
        raise HTTPException(status_code=400, detail=f"Chunk {chunk_index} is empty.")

    # 6. Write chunk bytes to an individual chunk file
    temp_path = session["temp_file_path"]
    chunk_file_path = f"{temp_path}_{chunk_index}"
    t1 = time.perf_counter()
    try:
        with open(chunk_file_path, "wb") as f:
            shutil.copyfileobj(chunk.file, f)
    except OSError as e:
        raise HTTPException(status_code=500, detail=str(e))
    t_file_write = time.perf_counter() - t1

    # 7. Record receipt in Redis
    t2 = time.perf_counter()
    record_chunk_received(session_id, chunk_index)
    t_redis_update = time.perf_counter() - t2
    
    received.add(chunk_index)

    logger.info(
        f"[ChunkUpload] Chunk {chunk_index}/{total_chunks - 1} written for "
        f"session {session_id} ({chunk_size / (1024**2):.1f}MB)"
    )

    return {
        "received": chunk_index,
        "chunks_received": len(received),
        "total_chunks": total_chunks,
    }


@router.post("/file/chunk/{session_id}/finalize")
def finalize_chunked_upload(
    session_id: str,
    request: Request,
    user: dict = Depends(require_auth),
):
    """Verify all chunks are present, rename the assembled file, and submit to Celery.

    After this call the pipeline is identical to the existing /file endpoint:
    process_file_task receives the same (task_id, file_path, ...) arguments
    and the Celery workers are completely unmodified.

    Returns the same shape as POST /file — { task_id, status: "pending" }.
    """
    import shutil
    from app.models import TaskStatus
    from app.services.chunk_upload_service import (
        get_session,
        get_received_indexes,
        is_complete,
        delete_session,
    )
    from app.services.transcription_service import _get_priority_for_user

    user_id = user["sub"]
    client_ip = request.client.host if request.client else "Unknown"

    # 1. Load and validate session
    session = get_session(session_id)
    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Upload session not found or expired."
        )
    if session.get("user_id") != user_id:
        raise HTTPException(status_code=403, detail="Not your upload session.")

    # 2. Verify all chunks arrived
    total = int(session["total_chunks"])
    if not is_complete(session):
        received = get_received_indexes(session)
        missing = sorted(set(range(total)) - received)
        raise HTTPException(
            status_code=409,
            detail=f"Upload incomplete. Missing chunk indexes: {missing[:20]}"
                   + (" (and more)" if len(missing) > 20 else ""),
        )

    # 3. Assemble final file from individual per-chunk files (order-independent upload)
    task_id      = session["task_id"]
    # Defense-in-depth: re-sanitize even though init already did. Guards against
    # pre-existing sessions and any future code path that bypasses init.
    original_fn  = _sanitize_upload_filename(session["filename"])
    source_name  = session.get("source_name") or None
    temp_path    = session["temp_file_path"]
    final_path   = settings.UPLOAD_DIR / f"{task_id}_{original_fn}"

    try:
        with open(final_path, "wb") as outfile:
            for i in range(total):
                chunk_file = f"{temp_path}_{i}"
                with open(chunk_file, "rb") as infile:
                    shutil.copyfileobj(infile, outfile)
                os.remove(chunk_file)  # Delete immediately to minimise peak disk usage
    except Exception as e:
        # Clean up any partial final file so it doesn't look like a valid upload
        try:
            if os.path.exists(final_path):
                os.remove(final_path)
        except OSError:
            pass
        raise HTTPException(
            status_code=500,
            detail=f"Failed to assemble final file: {e}"
        )

    # 4. Submit to Celery — identical call to the existing /file endpoint
    try:
        from app.worker.tasks import process_file_task
        process_file_task.apply_async(
            args=[task_id, str(final_path), source_name, client_ip, user_id],
            priority=_get_priority_for_user(user_id),
        )
    except Exception as e:
        # Roll back: remove assembled file so it doesn't leave an orphaned large file
        try:
            os.remove(final_path)
        except OSError:
            pass
        raise HTTPException(
            status_code=500,
            detail=f"Failed to submit transcription task: {e}"
        )

    # 5. Clean up Redis session (task hash in Redis is preserved for polling)
    delete_session(session_id)

    logger.info(
        f"[ChunkUpload] Finalized: session={session_id} task={task_id} "
        f"file={final_path} user={user_id}"
    )

    return {
        "task_id": task_id,
        "status": TaskStatus.PENDING,
        "transcript": None,
        "summary": None,
        "output_folder": None,
    }


@router.delete("/file/chunk/{session_id}")
def cancel_chunked_upload(
    session_id: str,
    user: dict = Depends(require_auth),
):
    """Cancel an in-progress chunked upload and clean up temp files.

    Safe to call at any point before finalize. After finalize, the session is
    already gone — cancelling the submitted Celery task uses the existing
    /api/transcripts/{task_id}/cancel endpoint instead.
    """
    from app.services.chunk_upload_service import get_session, delete_session

    user_id = user["sub"]

    session = get_session(session_id)
    if session is None:
        # Already expired or finalised — treat as success (idempotent)
        return {"cancelled": True, "note": "Session already gone."}

    if session.get("user_id") != user_id:
        raise HTTPException(status_code=403, detail="Not your upload session.")

    # Delete all per-chunk fragment files for this session
    temp_path = session.get("temp_file_path", "")
    if temp_path:
        import glob as _glob
        chunk_files = _glob.glob(f"{temp_path}_*")
        for chunk_file in chunk_files:
            try:
                os.remove(chunk_file)
            except OSError as e:
                logger.warning(f"[ChunkUpload] Cancel: could not delete {chunk_file}: {e}")
        logger.info(
            f"[ChunkUpload] Cancelled: deleted {len(chunk_files)} chunk file(s) "
            f"matching {temp_path}_*"
        )

    # Delete Redis task hash (task was never submitted to Celery)
    task_id = session.get("task_id")
    if task_id:
        try:
            import redis as redis_lib
            r = redis_lib.from_url(settings.REDIS_URL)
            r.delete(f"task:{task_id}")
        except Exception as e:
            logger.warning(f"[ChunkUpload] Cancel: could not delete task:{task_id}: {e}")

    # Delete the session itself
    delete_session(session_id)

    logger.info(f"[ChunkUpload] Session {session_id} cancelled by user {user_id}")
    return {"cancelled": True}
