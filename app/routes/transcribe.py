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
from app.services.user_service import get_available_credits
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
        import math
        from fastapi.responses import JSONResponse
        
        # Calculate file size quickly
        file.file.seek(0, 2)
        file_size_bytes = file.file.tell()
        file.file.seek(0)
        
        ext = file.filename.split('.')[-1].lower() if file.filename else ""
        if ext == "wav":
            estimated_wav_bytes = file_size_bytes * 1.0
        elif ext in ["mp4", "mov", "avi"]:
            estimated_wav_bytes = file_size_bytes * 1.3
        elif ext in ["mp3", "m4a", "aac"]:
            estimated_wav_bytes = file_size_bytes * 1.8
        else:
            estimated_wav_bytes = file_size_bytes * 1.5
            
        chunks = math.ceil(estimated_wav_bytes / (23 * 1024 * 1024))
        if chunks < 1:
            chunks = 1
            
        try:
            balance = get_available_credits(user_id)
            if balance < chunks:
                return JSONResponse(status_code=402, content={
                    "error": "insufficient_credits",
                    "message": f"This file requires approximately {chunks} credits but you only have {balance}. Please top up and try again.",
                    "credits_required": chunks,
                    "credits_available": balance
                })
        except Exception as e:
            if isinstance(e, JSONResponse):
                return e
            # Log error but proceed to let worker do safe final check
            logger.error(f"Failed to check balance in pre-flight: {e}")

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

        try:
            balance = get_available_credits(user_id)
            duration_seconds = 0
            
            try:
                res = subprocess.run(
                    ["yt-dlp", "--print", "duration", api_request.video_url],
                    capture_output=True, text=True, timeout=3.0
                )
                if res.returncode == 0 and res.stdout.strip().isdigit():
                    duration_seconds = int(res.stdout.strip())
            except Exception:
                pass # Skip if timeout or error
                
            if duration_seconds > 0:
                estimated_wav_bytes = duration_seconds * 32000 * 1.1
                chunks = math.ceil(estimated_wav_bytes / (23 * 1024 * 1024))
                if chunks < 1:
                    chunks = 1
                    
                if balance < chunks:
                    return JSONResponse(status_code=402, content={
                        "error": "insufficient_credits",
                        "message": f"This video is approximately {duration_seconds}s and requires {chunks} credits but you only have {balance}. Please top up and try again.",
                        "credits_required": chunks,
                        "credits_available": balance,
                        "estimated_duration_seconds": duration_seconds
                    })
            else:
                # Fallback if duration couldn't be fetched
                if balance < 1.0:
                    return JSONResponse(status_code=402, content={
                         "error": "insufficient_credits",
                         "message": "Insufficient credits to process video.",
                         "credits_required": 1,
                         "credits_available": balance
                    })

        except Exception as e:
            if isinstance(e, JSONResponse):
                return e
            logger.error(f"Failed to check balance in pre-flight: {e}")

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

