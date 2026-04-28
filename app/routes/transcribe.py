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
        from app.services.user_service import get_user_profile, get_available_credits
        import math
        from fastapi.responses import JSONResponse

        profile = get_user_profile(user_id)
        tier = profile.get("subscription_tier", "free")
        is_free_tier = tier == "free"

        # Get file size
        file.file.seek(0, 2)
        file_size_bytes = file.file.tell()
        file.file.seek(0)

        file_size_mb = file_size_bytes / (1024 * 1024)

        # Calculate credits required based on tier
        if is_free_tier:
            credits_required = math.ceil(file_size_mb / 20)
        else:
            credits_required = math.ceil(file_size_mb / 60)

        if credits_required < 1:
            credits_required = 1

        balance = get_available_credits(user_id)

        if balance < credits_required:
            reset_msg = " or wait for your daily reset at 12:00 PM UTC" if is_free_tier else ""
            return JSONResponse(status_code=402, content={
                "error": "insufficient_credits",
                "message": f"Not enough credits. You have {int(balance)} credit(s) remaining. Buy more credits{reset_msg}.",
                "credits_required": credits_required,
                "credits_available": int(balance),
                "file_size_mb": round(file_size_mb, 1),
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

        is_free_tier = tier == "free"  # includes trial users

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

        # Calculate credits required based on tier
        duration_minutes = duration_seconds / 60 if duration_seconds > 0 else 1

        if is_free_tier:
            credits_required = math.ceil(duration_minutes / 10)
        else:
            credits_required = math.ceil(duration_minutes / 30)

        if credits_required < 1:
            credits_required = 1

        # Check available credits
        balance = get_available_credits(user_id)

        if balance < credits_required:
            reset_msg = " or wait for your daily reset at 12:00 PM UTC" if is_free_tier else ""
            return JSONResponse(status_code=402, content={
                "error": "insufficient_credits",
                "message": f"Not enough credits. You have {int(balance)} credit(s) remaining. Buy more credits{reset_msg}.",
                "credits_required": credits_required,
                "credits_available": int(balance),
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

