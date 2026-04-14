"""Celery tasks for transcription processing.

This module contains the Celery tasks that workers execute for
file and URL transcription. Each worker uses its own GROQ_API_KEY
from the environment.

Task Flow:
1. Worker picks up task from Redis queue
2. Updates task status to Redis (including started_at timestamp)
3. Extracts audio (file) or downloads audio (URL)
4. Transcribes via Groq Whisper API
5. Saves transcript to disk
6. Updates final status to Redis

Stale Task Handling:
- Tasks that have been "processing" for more than 15 minutes are considered stale
- The queue_monitor service periodically cancels stale tasks so they can be retried
"""

import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

from celery import Task

from app.config import settings
from app.celery_app import STALE_TASK_TIMEOUT_SECONDS
from app.services.audio_extractor import AudioExtractor
from app.services.downloader import Downloader
from app.services.groq_whisper import GroqWhisperService
from app.services.output_manager import OutputManager
from app.services.exceptions import (
    AudioExtractorError,
    DownloaderError,
    GroqWhisperError,
    OutputManagerError,
)

# Import Supabase storage service
from app.services.supabase_storage_service import save_transcription, save_url_cache

logger = logging.getLogger(__name__)


def get_redis_client():
    """Get Redis client for task status updates."""
    import redis
    redis_url = os.getenv("REDIS_URL", "redis://transcriber_redis:6379/0")
    return redis.from_url(redis_url)


def update_task_status(
    task_id: str,
    status: str,
    step: Optional[str] = None,
    transcript: Optional[str] = None,
    summary: Optional[str] = None,
    output_folder: Optional[str] = None,
    error: Optional[str] = None,
    duration_seconds: Optional[float] = None,
    groq_tokens: Optional[int] = None,
    ollama_tokens: Optional[int] = None,
    worker: Optional[str] = None,
    source_name: Optional[str] = None,
) -> None:
    """Update task status in Redis.

    Args:
        task_id: Unique task identifier.
        status: Task status (pending, processing, completed, failed).
        step: Current processing step.
        transcript: Transcription result.
        summary: Summary result.
        output_folder: Path to output folder.
        error: Error message if failed.
        duration_seconds: Total processing time.
        groq_tokens: Tokens used by Groq.
        ollama_tokens: Tokens used by Ollama.
        worker: Worker name handling this task.
        source_name: Source name (filename or video title).
    """
    try:
        client = get_redis_client()
        key = f"task:{task_id}"

        # Build update dict
        update_data = {
            "status": status,
            "step": step or "",
            "transcript": transcript or "",
            "summary": summary or "",
            "output_folder": output_folder or "",
            "error": error or "",
            "duration_seconds": str(duration_seconds) if duration_seconds else "",
            "groq_tokens": str(groq_tokens) if groq_tokens is not None else "0",
            "ollama_tokens": str(ollama_tokens) if ollama_tokens is not None else "0",
        }

        if worker:
            update_data["worker"] = worker

        if source_name is not None:
            update_data["source_name"] = source_name

        if status == "completed":
            update_data["completed_at"] = str(time.time())

        # Use hset for hash operations to match status.py
        client.hset(key, mapping=update_data)
        # Set expiry to 7 days
        client.expire(key, 604800)
        logger.info(f"Updated task {task_id} status: {status} ({step or 'no step'})")
    except Exception as e:
        logger.error(f"Failed to update task status in Redis: {e}")


class TranscriptionTask(Task):
    """Base task class for transcription tasks."""

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """Handle task failure."""
        logger.error(f"Task {task_id} failed: {exc}")
        update_task_status(task_id, "failed", error=str(exc))

    def before_start(self, task_id, args, kwargs):
        """Called before task starts.

        Checks if task has been processing too long (stale) and cancels it
        if it has exceeded the stale timeout. Also records the started_at
        timestamp so the queue_monitor can detect stale tasks.
        """
        import redis

        redis_url = os.getenv("REDIS_URL", "redis://transcriber_redis:6379/0")
        client = redis.from_url(redis_url)
        task_key = f"task:{task_id}"

        # Get current task data
        task_data = client.hgetall(task_key)
        if task_data:
            started_at = None
            for key, value in task_data.items():
                key_str = key.decode('utf-8') if isinstance(key, bytes) else key
                if key_str == "started_at":
                    value_str = value.decode('utf-8') if isinstance(value, bytes) else value
                    started_at = float(value_str) if value_str else None
                    break

            # If already has a started_at, check if stale (worker crashed and task was re-queued)
            if started_at:
                elapsed = time.time() - started_at
                if elapsed > STALE_TASK_TIMEOUT_SECONDS:
                    logger.warning(f"Task {task_id} is stale (started {elapsed:.0f}s ago, limit {STALE_TASK_TIMEOUT_SECONDS}s). Cancelling.")
                    update_task_status(task_id, "failed", error=f"Task timed out after {STALE_TASK_TIMEOUT_SECONDS // 60} minutes (stale)")
                    self.request.chain = None
                    raise Task.retry(exc=Exception(f"Task {task_id} is stale"), countdown=0, max_retries=0)

        # Record started_at timestamp so queue_monitor can track staleness
        client.hset(task_key, "started_at", str(time.time()))
        client.expire(task_key, 604800)

        # Get worker name from request hostname
        if hasattr(self, 'request') and self.request.hostname:
            worker_name = self.request.hostname
            update_task_status(task_id, "processing", step="queued", worker=worker_name)

        return super().before_start(task_id, args, kwargs)


class ProcessFileTranscriptionTask(TranscriptionTask):
    """Celery task for processing file transcription."""

    def run(self, task_id: str, file_path: str, source_name: Optional[str], client_ip: str) -> dict:
        """Execute file transcription.

        With bind=True, 'self' is automatically passed as the first argument by Celery.
        """
        start_time = time.time()
        task_groq_tokens = 0
        extracted_path = None

        # Get worker name from request hostname (available via self)
        worker_name = self.request.hostname if hasattr(self, 'request') else os.getenv("WORKER_NAME", "unknown")

        # Use API key from environment (each worker has its own)
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise GroqWhisperError("GROQ_API_KEY is not set")

        try:
            update_task_status(task_id, "processing", step="uploading", worker=worker_name)
            logger.info(f"Processing file transcription for task {task_id} on {worker_name}")

            # Initialize services
            audio_extractor = AudioExtractor(settings.UPLOAD_DIR)
            whisper_service = GroqWhisperService(api_key=api_key)
            output_manager = OutputManager(settings.OUTPUT_DIR)

            # Generate output path for WAV
            audio_path = str(settings.UPLOAD_DIR / f"{task_id}.wav")

            # Extract audio from file
            update_task_status(task_id, "processing", step="extracting")
            extracted_path = audio_extractor.extract_audio_from_file(file_path, audio_path)

            # Transcribe via Groq cloud
            update_task_status(task_id, "processing", step="transcribing")
            transcript = whisper_service.transcribe_audio(extracted_path)
            # Track tokens (Groq doesn't return token count in same way, use char count as proxy)
            task_groq_tokens = len(transcript) // 4  # rough token estimate

            # Save transcript only (no summary - generated on-demand)
            update_task_status(task_id, "processing", step="saving")
            if not source_name:
                source_name = Path(file_path).stem

            folder_path, _, _ = output_manager.save_transcript_only(transcript, source_name)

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
                    f"Groq Tokens: {task_groq_tokens}\n"
                )
                with open(Path(folder_path) / "transcriber_logs.txt", "w", encoding="utf-8") as f:
                    f.write(log_content)
            except Exception as e:
                logger.error(f"Failed to write transcriber log: {e}")

            # Save to Supabase (don't fail task if Supabase is down)
            try:
                from app.services.supabase_storage_service import save_transcription
                save_transcription(user_id=getattr(self.request, 'user_id', 'unknown'), task_id=task_id, data={
                    "source_type": "file",
                    "source_name": source_name,
                    "transcript": transcript,
                    "summary": "",  # Summary generated on-demand
                    "duration_seconds": round(duration, 2),
                    "groq_tokens": task_groq_tokens,
                    "content_type": "audio"
                })
            except Exception as e:
                logger.error(f"Failed to save file transcription to Supabase: {e}")

            # Update final status
            update_task_status(
                task_id,
                "completed",
                transcript=transcript,
                output_folder=folder_path,
                duration_seconds=round(duration, 2),
                groq_tokens=task_groq_tokens,
                source_name=source_name,
            )

            logger.info(
                f"Task {task_id} completed successfully in {duration:.2f}s "
                f"with Groq: {task_groq_tokens} tokens"
            )

            return {
                "task_id": task_id,
                "status": "completed",
                "transcript": transcript,
                "output_folder": folder_path,
                "duration_seconds": round(duration, 2),
                "groq_tokens": task_groq_tokens,
            }

        except (AudioExtractorError, GroqWhisperError, OutputManagerError) as e:
            logger.error(f"Processing error for task {task_id}: {e}")
            update_task_status(task_id, "failed", error=str(e))
            raise

        except Exception as e:
            logger.error(f"Unexpected error for task {task_id}: {e}")
            update_task_status(task_id, "failed", error=str(e))
            raise

        finally:
            # Clean up extracted audio if it exists and hasn't been cleaned up
            if extracted_path:
                try:
                    if os.path.exists(extracted_path):
                        os.remove(extracted_path)
                except OSError:
                    pass


class ProcessURLTranscriptionTask(TranscriptionTask):
    """Celery task for processing URL transcription."""

    def run(self, task_id: str, video_url: str, source_name: Optional[str], client_ip: str) -> dict:
        """Execute URL transcription.

        With bind=True, 'self' is automatically passed as the first argument by Celery.
        """
        start_time = time.time()
        task_groq_tokens = 0
        audio_path = None

        # Get worker name from request hostname (available via self)
        worker_name = self.request.hostname if hasattr(self, 'request') else os.getenv("WORKER_NAME", "unknown")

        # Use API key from environment (each worker has its own)
        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            raise GroqWhisperError("GROQ_API_KEY is not set")

        try:
            update_task_status(task_id, "processing", step="uploading", worker=worker_name)
            logger.info(f"Processing URL transcription for task {task_id} on {worker_name}: {video_url}")

            # Initialize services
            downloader = Downloader(settings.UPLOAD_DIR)
            whisper_service = GroqWhisperService(api_key=api_key)
            output_manager = OutputManager(settings.OUTPUT_DIR)

            # Download audio and get video title
            update_task_status(task_id, "processing", step="downloading", worker=worker_name)
            audio_path, video_title = downloader.download_audio_from_url(video_url)

            # Use video title as source_name if not provided
            if not source_name:
                source_name = video_title

            # Transcribe via Groq cloud
            update_task_status(task_id, "processing", step="transcribing")
            transcript = whisper_service.transcribe_audio(audio_path)
            # Track tokens (Groq doesn't return token count in same way, use char count as proxy)
            task_groq_tokens = len(transcript) // 4  # rough token estimate

            # Save transcript only (no summary - generated on-demand)
            update_task_status(task_id, "processing", step="saving")
            folder_path, _, _ = output_manager.save_transcript_only(transcript, source_name)

            # Clean up audio file
            try:
                if audio_path and os.path.exists(audio_path):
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
                    f"Groq Tokens: {task_groq_tokens}\n"
                )
                with open(Path(folder_path) / "transcriber_logs.txt", "w", encoding="utf-8") as f:
                    f.write(log_content)
            except Exception as e:
                logger.error(f"Failed to write transcriber log: {e}")

            # Save to Supabase (don't fail task if Supabase is down)
            try:
                from app.services.supabase_storage_service import save_transcription, save_url_cache
                # Save transcription to user's records
                save_transcription(user_id=getattr(self.request, 'user_id', 'unknown'), task_id=task_id, data={
                    "source_type": "url",
                    "source_name": source_name,
                    "source_url": video_url,
                    "transcript": transcript,
                    "summary": "",  # Summary generated on-demand
                    "duration_seconds": round(duration, 2),
                    "groq_tokens": task_groq_tokens,
                    "content_type": "video"
                })
                # Also save to URL cache for future reuse
                save_url_cache(source_url=video_url, data={
                    "transcript": transcript,
                    "summary": "",  # Summary generated on-demand
                    "duration_seconds": round(duration, 2),
                    "groq_tokens": task_groq_tokens,
                    "source_name": source_name,
                    "content_type": "video"
                })
            except Exception as e:
                logger.error(f"Failed to save URL transcription to Supabase: {e}")

            # Update final status
            update_task_status(
                task_id,
                "completed",
                transcript=transcript,
                output_folder=folder_path,
                duration_seconds=round(duration, 2),
                groq_tokens=task_groq_tokens,
                source_name=source_name,
            )

            logger.info(
                f"Task {task_id} completed successfully in {duration:.2f}s "
                f"with Groq: {task_groq_tokens} tokens"
            )

            return {
                "task_id": task_id,
                "status": "completed",
                "transcript": transcript,
                "output_folder": folder_path,
                "duration_seconds": round(duration, 2),
                "groq_tokens": task_groq_tokens,
            }

        except (DownloaderError, GroqWhisperError, OutputManagerError) as e:
            logger.error(f"Processing error for task {task_id}: {e}")
            update_task_status(task_id, "failed", error=str(e))
            raise

        except Exception as e:
            logger.error(f"Unexpected error for task {task_id}: {e}")
            update_task_status(task_id, "failed", error=str(e))
            raise

        finally:
            # Clean up audio file if it exists
            if audio_path:
                try:
                    if os.path.exists(audio_path):
                        os.remove(audio_path)
                except OSError:
                    pass


# Import celery_app from the factory module to avoid circular imports
from app.celery_app import celery_app

# Create Celery tasks using proper task classes
process_file_task = celery_app.register_task(ProcessFileTranscriptionTask())
process_url_task = celery_app.register_task(ProcessURLTranscriptionTask())
