"""Transcription routes for URL and file upload."""
import html
import logging
import os
import re
from typing import Optional
from urllib.parse import urlparse
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, Request, Depends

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
    process_transcript as service_process_transcript
)
from app.services.user_service import get_available_credits, get_user_profile
from app.services.exceptions import NotFoundError, ServiceUnavailableError
from app.middleware.auth import require_auth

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
    """Basic URL format validation."""
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"Invalid URL format: {url}")
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"URL must use http or https scheme")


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

        free_cost = math.ceil(estimated_minutes / 10)
        free_used = min(free_credits, free_cost)
        minutes_after_free = max(0, estimated_minutes - (free_used * 10))
        paid_cost = math.ceil(minutes_after_free / 30) if minutes_after_free > 0 else 0
        paid_available = basic_credits + pro_credits

        if free_credits < free_cost and paid_available < paid_cost:
            # Send notification for insufficient credits
            try:
                from app.services.notification_service import create_notification
                create_notification(
                    user_id=user_id,
                    type="transcription",
                    title="Transcription failed",
                    message="Not enough credits. Please purchase more to continue.",
                    link="/pricing",
                    metadata={"reason": "insufficient_credits"}
                )
            except Exception:
                pass
            return JSONResponse(status_code=402, content={
                "error": "insufficient_credits",
                "message": f"Not enough credits. You have {int(free_credits)} free and {int(paid_available)} paid credit(s) remaining. Buy more credits or wait for your daily reset at 12:00 PM UTC.",
                "credits_required": free_cost + paid_cost,
                "free_credits_available": int(free_credits),
                "paid_credits_available": int(paid_available),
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

        # Calculate cost using split logic
        # Step 1: How many free credits will be used?
        free_cost = math.ceil(duration_minutes / 10)
        free_used = min(free_credits, free_cost)
        minutes_after_free = max(0, duration_minutes - (free_used * 10))

        # Step 2: How many paid credits needed for remainder?
        paid_cost = math.ceil(minutes_after_free / 30) if minutes_after_free > 0 else 0
        paid_available = basic_credits + pro_credits

        # Check if enough total credits
        total_cost_display = free_used + paid_cost

        if free_credits < free_cost and paid_available < paid_cost:
            # Not enough of either — send notification
            try:
                from app.services.notification_service import create_notification
                create_notification(
                    user_id=user_id,
                    type="transcription",
                    title="Transcription failed",
                    message="Not enough credits. Please purchase more to continue.",
                    link="/pricing",
                    metadata={"reason": "insufficient_credits"}
                )
            except Exception:
                pass
            return JSONResponse(status_code=402, content={
                "error": "insufficient_credits",
                "message": f"Not enough credits. You have {int(free_credits)} free and {int(paid_available)} paid credit(s) remaining. Buy more credits or wait for your daily reset at 12:00 PM UTC.",
                "credits_required": total_cost_display,
                "free_credits_available": int(free_credits),
                "paid_credits_available": int(paid_available),
                "duration_seconds": duration_seconds,
            })

        if paid_cost > 0 and paid_available < paid_cost:
            # Send notification for insufficient paid credits
            try:
                from app.services.notification_service import create_notification
                create_notification(
                    user_id=user_id,
                    type="transcription",
                    title="Transcription failed",
                    message="Not enough credits. Please purchase more to continue.",
                    link="/pricing",
                    metadata={"reason": "insufficient_credits"}
                )
            except Exception:
                pass
            return JSONResponse(status_code=402, content={
                "error": "insufficient_credits",
                "message": f"Not enough credits. You need {paid_cost} paid credit(s) but have {int(paid_available)} remaining. Buy more credits.",
                "credits_required": paid_cost,
                "paid_credits_available": int(paid_available),
                "duration_seconds": duration_seconds,
            })

        # Process URL through service
        result = service_transcribe_url(
            video_url=api_request.video_url,
            source_name=safe_source_name,
            client_ip=client_ip,
            user_id=user_id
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

