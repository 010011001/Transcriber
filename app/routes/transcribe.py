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
    process_transcript as service_process_transcript,
    list_outputs as service_list_outputs
)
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
async def transcribe_file(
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

        # Read file content
        content = await file.read()

        # Get client IP
        client_ip = request.client.host if request.client else "Unknown"

        # Extract user ID from auth
        user_id = user["sub"]

        # Sanitize source_name
        safe_source_name = _sanitize_source_name(source_name)

        # Process file through service
        result = await service_transcribe_file(
            content=content,
            filename=file.filename or "upload",
            source_name=safe_source_name,
            client_ip=client_ip,
            user_id=user_id
        )

        return TranscriptionResponse(**result)

    except ValueError as e:
        if "File size exceeds" in str(e):
            raise HTTPException(status_code=413, detail=str(e))
        elif "capacity" in str(e):
            raise HTTPException(status_code=503, detail=str(e))
        else:
            raise HTTPException(status_code=400, detail=str(e))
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
async def transcribe_url(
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

        # Process URL through service
        result = service_transcribe_url(
            video_url=api_request.video_url,
            source_name=safe_source_name,
            client_ip=client_ip,
            user_id=user_id
        )

        return TranscriptionResponse(**result)

    except ValueError as e:
        if "busy" in str(e) or "capacity" in str(e):
            raise HTTPException(status_code=503, detail=str(e))
        else:
            raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post(
    "/process",
    response_model=ProcessResponse,
    responses={
        500: {"detail": "Processing error"},
    }
)
async def process_transcript(request: ProcessRequest, user = Depends(require_auth)):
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
outputs_router = APIRouter(prefix="", tags=["outputs"])


@outputs_router.get(
    "/outputs",
    response_model=list,
)
async def list_outputs():
    """List all output folders.

    Returns a list of all output folders in the outputs directory,
    with their date and source information.
    """
    try:
        return service_list_outputs()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
