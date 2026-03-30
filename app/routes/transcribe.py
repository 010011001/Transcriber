"""Transcription routes for URL and file upload."""
import logging
import os
import uuid
from pathlib import Path
from typing import Optional
import aiofiles
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, Request

from app.config import settings
from app.models import (
    ProcessAction,
    ProcessRequest,
    ProcessResponse,
    TaskStatus,
    TranscriptionResponse,
    VideoURLRequest,
)
from app.services.ollama_processor import OllamaProcessor, OllamaProcessorError
from app.services.queue_monitor import is_queue_full

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/transcribe", tags=["transcription"])

# Celery tasks import
from app.worker.tasks import process_file_task, process_url_task


def get_ollama_processor() -> OllamaProcessor:
    """Get Ollama processor instance."""
    return OllamaProcessor(host=settings.OLLAMA_HOST)


def create_task_in_redis(task_id: str, source_name: Optional[str] = None) -> None:
    """Initialize a new task in Redis storage."""
    import redis
    from datetime import datetime

    redis_client = redis.from_url(settings.REDIS_URL)
    task_key = f"task:{task_id}"

    redis_client.hset(task_key, mapping={
        "status": TaskStatus.PENDING.value,
        "step": "uploading",
        "transcript": "",
        "summary": "",
        "output_folder": "",
        "error": "",
        "created_at": str(datetime.now().timestamp()),
        "completed_at": "",
        "duration_seconds": "",
        "groq_tokens": "0",
        "ollama_tokens": "0",
        "source_name": source_name or "",
    })
    # Set expiry to 7 days
    redis_client.expire(task_key, 604800)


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
    # Validate file size
    content = await file.read()
    file_size = len(content)

    if file_size > settings.MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File size exceeds maximum allowed size of {settings.MAX_FILE_SIZE_MB}MB"
        )

    if file_size == 0:
        raise HTTPException(
            status_code=400,
            detail="Empty file uploaded"
        )

    # Check queue size — reject with 503 if at capacity
    if is_queue_full():
        raise HTTPException(
            status_code=503,
            detail="Server is at capacity. Please try again later."
        )

    # Generate unique task ID
    task_id = str(uuid.uuid4())
    create_task_in_redis(task_id, source_name)

    # Save uploaded file temporarily
    original_filename = file.filename or "upload"
    temp_file_path = settings.UPLOAD_DIR / f"{task_id}_{original_filename}"

    try:
        async with aiofiles.open(temp_file_path, 'wb') as f:
            await f.write(content)

        # Get client IP
        client_ip = request.client.host if request.client else "Unknown"

        # Submit to Celery queue
        process_file_task.delay(
            task_id,
            str(temp_file_path),
            source_name,
            client_ip
        )

        return TranscriptionResponse(
            task_id=task_id,
            status=TaskStatus.PENDING,
            transcript=None,
            summary=None,
            output_folder=None,
        )

    except Exception as e:
        try:
            os.remove(temp_file_path)
        except OSError:
            pass
        raise HTTPException(
            status_code=500,
            detail=f"Failed to process upload: {str(e)}"
        )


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
    # Reject if queue is full (>= 24 jobs)
    if is_queue_full():
        raise HTTPException(
            status_code=503,
            detail="Server is busy. Please try again in a few minutes."
        )

    # Generate unique task ID
    task_id = str(uuid.uuid4())
    create_task_in_redis(task_id, api_request.source_name)

    # Get client IP
    client_ip = request.client.host if request.client else "Unknown"

    # Submit to Celery queue
    logger.info(f"SUBMIT URL TASK: task_id={task_id}, video_url={api_request.video_url}, source_name={api_request.source_name}")
    process_url_task.delay(
        task_id,
        api_request.video_url,
        api_request.source_name,
        client_ip
    )

    return TranscriptionResponse(
        task_id=task_id,
        status=TaskStatus.PENDING,
        transcript=None,
        summary=None,
        output_folder=None,
    )


@router.post(
    "/process",
    response_model=ProcessResponse,
    responses={
        500: {"detail": "Processing error"},
    }
)
async def process_transcript(request: ProcessRequest):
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
    ollama_processor = get_ollama_processor()

    try:
        if request.action == ProcessAction.SUMMARISE:
            result_text, _, _ = ollama_processor.summarise(request.transcript)
        elif request.action == ProcessAction.CLEAN:
            result_text, _, _ = ollama_processor.clean_transcript(request.transcript)
        elif request.action == ProcessAction.ACTION_ITEMS:
            result_text, _, _ = ollama_processor.extract_action_items(request.transcript)
        elif request.action == ProcessAction.TRANSLATE:
            if not request.language:
                raise HTTPException(
                    status_code=400,
                    detail="Language parameter is required for translate action"
                )
            result_text, _, _ = ollama_processor.translate(request.transcript, request.language)
        else:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown action: {request.action}"
            )

        return ProcessResponse(result=result_text, action=request.action)

    except OllamaProcessorError as e:
        logger.error(f"Ollama processing error: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to process transcript: {str(e)}"
        )
    except Exception as e:
        logger.error(f"Unexpected error processing transcript: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to process transcript: {str(e)}"
        )


# Separate router for outputs to keep paths clean
from app.services.output_manager import OutputManager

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
    output_manager = OutputManager(settings.OUTPUT_DIR)
    return output_manager.list_outputs()
