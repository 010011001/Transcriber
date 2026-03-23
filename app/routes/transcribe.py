"""Transcription routes for URL and file upload."""
import asyncio
import logging
import os
import time
import uuid
from pathlib import Path
from typing import Dict, Optional
import aiofiles
from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile, Request
from datetime import datetime

from app.config import settings
from app.models import (
    FileTranscribeRequest,
    ProcessAction,
    ProcessRequest,
    ProcessResponse,
    TaskStatus,
    TranscriptionResponse,
    UploadResponse,
    VideoURLRequest,
)
from app.services.audio_extractor import AudioExtractor, AudioExtractorError
from app.services.downloader import Downloader, DownloaderError
from app.services.ollama_processor import OllamaProcessor, OllamaProcessorError
from app.services.output_manager import OutputManager, OutputManagerError
from app.services.whisper import WhisperService, WhisperTranscriptionError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/transcribe", tags=["transcription"])

# In-memory task storage
tasks: Dict[str, Dict] = {}


def get_audio_extractor() -> AudioExtractor:
    """Get audio extractor instance."""
    return AudioExtractor(settings.UPLOAD_DIR)


def get_downloader() -> Downloader:
    """Get downloader instance."""
    return Downloader(settings.UPLOAD_DIR)


def get_whisper_service() -> WhisperService:
    """Get Whisper service instance."""
    return WhisperService(model=settings.WHISPER_MODEL)


def get_ollama_processor() -> OllamaProcessor:
    """Get Ollama processor instance."""
    return OllamaProcessor(host=settings.OLLAMA_HOST)


def get_output_manager() -> OutputManager:
    """Get output manager instance."""
    return OutputManager(settings.OUTPUT_DIR)


def log_transcription_stats(task_id: str, duration: float, tokens: int, source_name: str):
    """Log transcription stats to a central file."""
    from datetime import datetime
    log_file = Path("transcription_logs.txt")
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_entry = f"[{timestamp}] Task ID: {task_id} | Source: {source_name} | Duration: {duration}s | Tokens: {tokens}\n"
    try:
        with open(log_file, "a") as f:
            f.write(log_entry)
    except Exception as e:
        logger.error(f"Failed to write log: {e}")

def create_task(task_id: str, source_name: Optional[str] = None) -> None:
    """Initialize a new task in the task storage."""
    tasks[task_id] = {
        "status": TaskStatus.PENDING,
        "step": "uploading",
        "transcript": None,
        "summary": None,
        "output_folder": None,
        "error": None,
        "created_at": time.time(),
        "completed_at": None,
        "duration_seconds": None,
        "tokens_used": 0,
        "source_name": source_name,
    }


def update_task(task_id: str, **kwargs) -> None:
    """Update task fields."""
    if task_id in tasks:
        tasks[task_id].update(kwargs)


async def process_file_transcription(
    task_id: str,
    file_path: str,
    source_name: Optional[str] = None,
    client_ip: str = "Unknown"
) -> None:
    """Background task to process file upload transcription.

    Args:
        task_id: Unique task identifier.
        file_path: Path to the uploaded file.
        source_name: Optional custom source name for output folder.
    """
    start_time = time.time()
    total_tokens = 0

    try:
        update_task(task_id, status=TaskStatus.PROCESSING)
        logger.info(f"Processing file transcription for task {task_id}")

        # Initialize services
        audio_extractor = get_audio_extractor()
        whisper_service = get_whisper_service()
        ollama_processor = get_ollama_processor()
        output_manager = get_output_manager()

        # Generate output path for WAV
        audio_path = str(settings.UPLOAD_DIR / f"{task_id}.wav")

        # Extract audio from file
        update_task(task_id, status=TaskStatus.PROCESSING, step="extracting audio")
        extracted_path = await asyncio.to_thread(
            audio_extractor.extract_audio_from_file,
            file_path,
            audio_path
        )

        # Transcribe
        update_task(task_id, status=TaskStatus.PROCESSING, step="transcribing")
        transcript = await asyncio.to_thread(
            whisper_service.transcribe_audio,
            extracted_path
        )

        # Generate summary with Ollama
        update_task(task_id, status=TaskStatus.PROCESSING, step="summarising")
        summary_result = await asyncio.to_thread(
            ollama_processor.summarise,
            transcript
        )
        summary, summary_tokens = summary_result
        total_tokens += summary_tokens

        # Save outputs
        update_task(task_id, status=TaskStatus.PROCESSING, step="saving")
        # Use source_name if provided, otherwise use original filename
        if not source_name:
            source_name = Path(file_path).stem

        folder_path, _, _ = await asyncio.to_thread(
            output_manager.save_outputs,
            transcript,
            summary,
            source_name
        )

        # Clean up audio file
        try:
            os.remove(extracted_path)
            os.remove(file_path)
        except OSError:
            pass

        # Calculate duration
        duration = time.time() - start_time

        # Write transcriber_logs.txt to output folder
        try:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            log_content = (
                f"Date: {timestamp}\n"
                f"IP Address: {client_ip}\n"
                f"Source Type: File\n"
                f"Source Info: {source_name}\n"
                f"Duration: {duration:.2f} seconds\n"
                f"Tokens Used: {total_tokens}\n"
            )
            with open(Path(folder_path) / "transcriber_logs.txt", "w", encoding="utf-8") as f:
                f.write(log_content)
        except Exception as e:
            logger.error(f"Failed to write transcriber log: {e}")

        # Update task as completed
        update_task(
            task_id,
            status=TaskStatus.COMPLETED,
            transcript=transcript,
            summary=summary,
            output_folder=folder_path,
            completed_at=time.time(),
            duration_seconds=round(duration, 2),
            tokens_used=total_tokens,
        )
        logger.info(f"Task {task_id} completed successfully in {duration:.2f}s with {total_tokens} tokens")
        log_transcription_stats(task_id, round(duration, 2), total_tokens, source_name)

    except (AudioExtractorError, WhisperTranscriptionError, OllamaProcessorError, OutputManagerError) as e:
        logger.error(f"Processing error for task {task_id}: {e}")
        update_task(task_id, status=TaskStatus.FAILED, error=str(e))
    except Exception as e:
        logger.error(f"Unexpected error for task {task_id}: {e}")
        update_task(task_id, status=TaskStatus.FAILED, error=str(e))


async def process_url_transcription(
    task_id: str,
    video_url: str,
    source_name: Optional[str] = None,
    client_ip: str = "Unknown"
) -> None:
    """Background task to process URL transcription.

    Args:
        task_id: Unique task identifier.
        video_url: URL of the video to transcribe.
        source_name: Optional custom source name for output folder.
    """
    start_time = time.time()
    total_tokens = 0

    try:
        update_task(task_id, status=TaskStatus.PROCESSING)
        logger.info(f"Processing URL transcription for task {task_id}: {video_url}")

        # Initialize services
        downloader = get_downloader()
        whisper_service = get_whisper_service()
        ollama_processor = get_ollama_processor()
        output_manager = get_output_manager()

        # Download audio and get video title
        update_task(task_id, status=TaskStatus.PROCESSING, step="downloading")
        audio_path, video_title = await asyncio.to_thread(
            downloader.download_audio_from_url,
            video_url
        )

        # Use video title as source_name if not provided
        if not source_name:
            source_name = video_title

        # Transcribe
        update_task(task_id, status=TaskStatus.PROCESSING, step="transcribing")
        transcript = await asyncio.to_thread(
            whisper_service.transcribe_audio,
            audio_path
        )

        # Generate summary with Ollama
        update_task(task_id, status=TaskStatus.PROCESSING, step="summarising")
        summary_result = await asyncio.to_thread(
            ollama_processor.summarise,
            transcript
        )
        summary, summary_tokens = summary_result
        total_tokens += summary_tokens

        # Save outputs
        update_task(task_id, status=TaskStatus.PROCESSING, step="saving")
        folder_path, _, _ = await asyncio.to_thread(
            output_manager.save_outputs,
            transcript,
            summary,
            source_name
        )

        # Clean up audio file
        try:
            os.remove(audio_path)
        except OSError:
            pass

        # Calculate duration
        duration = time.time() - start_time

        # Write transcriber_logs.txt to output folder
        try:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            log_content = (
                f"Date: {timestamp}\n"
                f"IP Address: {client_ip}\n"
                f"Source Type: Link\n"
                f"Source Info: {video_url}\n"
                f"Name: {source_name}\n"
                f"Duration: {duration:.2f} seconds\n"
                f"Tokens Used: {total_tokens}\n"
            )
            with open(Path(folder_path) / "transcriber_logs.txt", "w", encoding="utf-8") as f:
                f.write(log_content)
        except Exception as e:
            logger.error(f"Failed to write transcriber log: {e}")

        # Update task as completed
        update_task(
            task_id,
            status=TaskStatus.COMPLETED,
            transcript=transcript,
            summary=summary,
            output_folder=folder_path,
            completed_at=time.time(),
            duration_seconds=round(duration, 2),
            tokens_used=total_tokens,
        )
        logger.info(f"Task {task_id} completed successfully in {duration:.2f}s with {total_tokens} tokens")
        log_transcription_stats(task_id, round(duration, 2), total_tokens, source_name)

    except (DownloaderError, WhisperTranscriptionError, OllamaProcessorError, OutputManagerError) as e:
        logger.error(f"Processing error for task {task_id}: {e}")
        update_task(task_id, status=TaskStatus.FAILED, error=str(e))
    except Exception as e:
        logger.error(f"Unexpected error for task {task_id}: {e}")
        update_task(task_id, status=TaskStatus.FAILED, error=str(e))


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
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    source_name: Optional[str] = Form(None),
):
    """Transcribe an uploaded audio or video file.

    Accepts a video or audio file upload, extracts the audio,
    transcribes it using local Whisper, generates a summary with Ollama,
    and saves both to an output folder.

    Args:
        background_tasks: FastAPI background tasks.
        file: Uploaded video or audio file.
        source_name: Optional custom name for the output folder.

    Returns:
        TranscriptionResponse with transcript, summary, and output folder path.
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

    # Generate unique task ID
    task_id = str(uuid.uuid4())
    create_task(task_id, source_name)

    # Save uploaded file temporarily
    original_filename = file.filename or "upload"
    temp_file_path = settings.UPLOAD_DIR / f"{task_id}_{original_filename}"

    try:
        async with aiofiles.open(temp_file_path, 'wb') as f:
            await f.write(content)

        # Get client IP
        client_ip = request.client.host if request.client else "Unknown"

        # Queue background processing
        background_tasks.add_task(
            process_file_transcription,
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
    background_tasks: BackgroundTasks,
):
    """Transcribe audio from a video URL.

    Downloads the video using yt-dlp, extracts the audio,
    transcribes it using local Whisper, generates a summary with Ollama,
    and saves both to an output folder.

    Args:
        request: VideoURLRequest containing the video URL and optional source name.
        background_tasks: FastAPI background tasks.

    Returns:
        TranscriptionResponse with transcript, summary, and output folder path.
    """
    # Generate unique task ID
    task_id = str(uuid.uuid4())
    create_task(task_id, api_request.source_name)

    # Get client IP
    client_ip = request.client.host if request.client else "Unknown"

    # Queue background processing
    background_tasks.add_task(
        process_url_transcription,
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
            result = ollama_processor.summarise(request.transcript)
        elif request.action == ProcessAction.CLEAN:
            result = ollama_processor.clean_transcript(request.transcript)
        elif request.action == ProcessAction.ACTION_ITEMS:
            result = ollama_processor.extract_action_items(request.transcript)
        elif request.action == ProcessAction.TRANSLATE:
            if not request.language:
                raise HTTPException(
                    status_code=400,
                    detail="Language parameter is required for translate action"
                )
            result = ollama_processor.translate(request.transcript, request.language)
        else:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown action: {request.action}"
            )

        return ProcessResponse(result=result, action=request.action)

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
    output_manager = get_output_manager()
    return output_manager.list_outputs()
