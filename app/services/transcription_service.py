"""Transcription service for handling file and URL transcription requests."""
import logging
import os
import uuid
from pathlib import Path
from typing import Optional, Dict, Any
import aiofiles
import redis
from datetime import datetime

from app.config import settings
from app.models import TaskStatus, ProcessAction
from app.services.ollama_processor import OllamaProcessor
from app.services.queue_monitor import is_queue_full
from app.services.output_manager import OutputManager
from app.services.exceptions import (
    ValidationError,
    ServiceUnavailableError,
    ProcessingError,
    NetworkError,
    StorageError,
    ConfigurationError
)

logger = logging.getLogger(__name__)


def get_ollama_processor() -> OllamaProcessor:
    """Get Ollama processor instance."""
    return OllamaProcessor(host=settings.OLLAMA_HOST)


def create_task_in_redis(task_id: str, source_name: Optional[str] = None, user_id: Optional[str] = None) -> None:
    """Initialize a new task in Redis storage."""
    try:
        redis_client = redis.from_url(settings.REDIS_URL)
    except Exception as e:
        raise ServiceUnavailableError(f"Redis connection failed: {e}")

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
        "user_id": user_id or "",
    })
    # Set expiry to 7 days
    redis_client.expire(task_key, 604800)


async def transcribe_file(
    content: bytes,
    filename: str,
    source_name: Optional[str] = None,
    client_ip: str = "Unknown",
    user_id: Optional[str] = None
) -> Dict[str, Any]:
    """Transcribe an uploaded audio or video file.

    Args:
        content: File content as bytes
        filename: Original filename
        source_name: Optional custom name for the output folder
        client_ip: Client IP address
        user_id: User ID from authentication

    Returns:
        Dictionary with task_id and status
    """
    # Validate file size
    file_size = len(content)

    if file_size > settings.MAX_FILE_SIZE_BYTES:
        raise ValidationError(f"File size exceeds maximum allowed size of {settings.MAX_FILE_SIZE_MB}MB")

    if file_size == 0:
        raise ValidationError("Empty file uploaded")

    # Check queue size — reject if at capacity
    if is_queue_full():
        raise ServiceUnavailableError("Server is at capacity. Please try again later.")

    # Generate unique task ID
    task_id = str(uuid.uuid4())
    create_task_in_redis(task_id, source_name, user_id)

    # Save uploaded file temporarily
    original_filename = filename or "upload"
    temp_file_path = settings.UPLOAD_DIR / f"{task_id}_{original_filename}"

    try:
        async with aiofiles.open(temp_file_path, 'wb') as f:
            await f.write(content)

        # Submit to Celery queue
        from app.worker.tasks import process_file_task
        process_file_task.delay(
            task_id,
            str(temp_file_path),
            source_name,
            client_ip
        )

        return {
            "task_id": task_id,
            "status": TaskStatus.PENDING,
            "transcript": None,
            "summary": None,
            "output_folder": None,
        }

    except Exception as e:
        try:
            os.remove(temp_file_path)
        except OSError:
            pass
        raise ProcessingError(f"Failed to process upload: {str(e)}")


def transcribe_url(
    video_url: str,
    source_name: Optional[str] = None,
    client_ip: str = "Unknown",
    user_id: Optional[str] = None
) -> Dict[str, Any]:
    """Transcribe audio from a video URL.

    Args:
        video_url: URL of the video to transcribe
        source_name: Optional custom name for the output folder
        client_ip: Client IP address
        user_id: User ID from authentication

    Returns:
        Dictionary with task_id and status
    """
    # Reject if queue is full
    if is_queue_full():
        raise ServiceUnavailableError("Server is busy. Please try again in a few minutes.")

    # Generate unique task ID
    task_id = str(uuid.uuid4())
    create_task_in_redis(task_id, source_name, user_id)

    # Submit to Celery queue
    logger.info(f"SUBMIT URL TASK: task_id={task_id}, video_url={video_url}, source_name={source_name}")
    from app.worker.tasks import process_url_task
    process_url_task.delay(
        task_id,
        video_url,
        source_name,
        client_ip
    )

    return {
        "task_id": task_id,
        "status": TaskStatus.PENDING,
        "transcript": None,
        "summary": None,
        "output_folder": None,
    }


def process_transcript(
    transcript: str,
    action: ProcessAction,
    language: Optional[str] = None,
    question: Optional[str] = None
) -> str:
    """Process a transcript with various actions using Ollama.

    Args:
        transcript: Transcript text to process
        action: Action to perform on the transcript
        language: Language for translation (required for translate action)

    Returns:
        Processed result text
    """
    ollama_processor = get_ollama_processor()

    try:
        if action == ProcessAction.SUMMARISE:
            result_text, _, _ = ollama_processor.summarise(transcript)
        elif action == ProcessAction.CLEAN:
            result_text, _, _ = ollama_processor.clean_transcript(transcript)
        elif action == ProcessAction.ACTION_ITEMS:
            result_text, _, _ = ollama_processor.extract_action_items(transcript)
        elif action == ProcessAction.TRANSLATE:
            if not language:
                raise ValidationError("Language parameter is required for translate action")
            result_text, _, _ = ollama_processor.translate(transcript, language)
        elif action == ProcessAction.QNA:
            if not question:
                raise ValidationError("Question parameter is required for ask action")
            result_text, _, _ = ollama_processor.ask(transcript, question)
        else:
            raise ValidationError(f"Unknown action: {action}")

        return result_text

    except Exception as e:
        logger.error(f"Ollama processing error: {e}")
        raise ProcessingError(f"Failed to process transcript: {str(e)}")


def list_outputs() -> list:
    """List all output folders.

    Returns:
        List of all output folders with their date and source information.
    """
    try:
        output_manager = OutputManager(settings.OUTPUT_DIR)
        return output_manager.list_outputs()
    except Exception as e:
        raise ServiceUnavailableError(f"Failed to list outputs: {e}")