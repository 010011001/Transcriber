"""Celery tasks for transcription processing.

This module contains the Celery tasks that workers execute for
file and URL transcription. Workers utilize the GroqKeyPool service
for distributed rate-limit management.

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
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

from celery import Task
from celery.exceptions import Ignore

from app.config import settings
from app.celery_app import STALE_TASK_TIMEOUT_SECONDS, celery_app
from app.services.audio_extractor import AudioExtractor
from app.services.downloader import Downloader
from app.services.groq_whisper import GroqWhisperService
from app.services.exceptions import (
    AudioExtractorError,
    DownloaderError,
    GroqWhisperError,
    ProcessingError,
    NetworkError,
)

# Import Supabase storage service
from app.services.supabase_storage_service import save_transcription, save_url_cache

logger = logging.getLogger(__name__)


@celery_app.task(name='app.worker.tasks.index_knowledge_document')
def index_knowledge_document(document_id,token):
    from app.services.knowledge_library import index_document
    return index_document(document_id,token)


@celery_app.task(name='app.worker.tasks.recover_knowledge_imports')
def recover_knowledge_imports():
    from app.services.supabase_client import get_supabase_client
    rows=get_supabase_client().from_('knowledge_documents').select('id,job_token').eq('status','queued').limit(25).execute().data or []
    for row in rows:
        index_knowledge_document.delay(row['id'],row['job_token'])
    return len(rows)


def get_media_duration_seconds(audio_path: str) -> float:
    """Return media duration in seconds via ffprobe (fallback 60s)."""
    import subprocess

    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "quiet",
                "-show_entries",
                "format=duration",
                "-of",
                "csv=p=0",
                audio_path,
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.stdout.strip():
            return max(1.0, float(res.stdout.strip()))
    except Exception as e:
        logger.warning(f"ffprobe duration failed for {audio_path}: {e}")
    return 60.0


def get_chunk_total_duration(chunks: list) -> float:
    """Compute total duration from chunk offsets + individual durations.

    Uses the last chunk's start_offset + its file duration as an upper bound.
    Falls back to 0.0 if no chunk data is available.
    """
    if not chunks:
        return 0.0
    try:
        last_chunk = chunks[-1]
        last_offset = float(last_chunk.get("start_offset_sec", 0.0))
        last_file_duration = get_media_duration_seconds(last_chunk["file"]) if os.path.exists(last_chunk["file"]) else 0.0
        return last_offset + last_file_duration
    except Exception as e:
        logger.warning(f"chunk duration calculation failed: {e}")
        return 0.0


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
    updated_balance: Optional[dict] = None,
    credits_cost: Optional[float] = None,
    created_via: Optional[str] = None,
    canonical_video_id: Optional[str] = None,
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

        if credits_cost is not None:
            update_data["credits_cost"] = str(credits_cost)
        if created_via is not None:
            update_data["created_via"] = created_via

        if worker:
            update_data["worker"] = worker

        if source_name is not None:
            update_data["source_name"] = source_name
            
        if updated_balance is not None:
            update_data["updated_balance"] = json.dumps(updated_balance)

        if canonical_video_id is not None:
            update_data["canonical_video_id"] = canonical_video_id

        if status == "completed":
            update_data["completed_at"] = str(time.time())

        # Use hset for hash operations to match status.py
        client.hset(key, mapping=update_data)
        # Set expiry to 7 days
        client.expire(key, 604800)
        from app.services.redis_service import sync_inflight
        sync_inflight(client, task_id, status)
        logger.info(f"Updated task {task_id} status: {status} ({step or 'no step'})")
    except Exception as e:
        logger.error(f"Failed to update task status in Redis: {e}")

def check_if_cancelled(task_id: str) -> bool:
    """Check Redis to see if the task has been cancelled mid-processing."""
    try:
        client = get_redis_client()
        status_raw = client.hget(f"task:{task_id}", "status")
        if status_raw:
            status_str = status_raw.decode('utf-8') if isinstance(status_raw, bytes) else status_raw
            return status_str == "cancelled"
    except Exception as e:
        logger.error(f"Failed to check if task {task_id} is cancelled: {e}")
    return False


class TranscriptionTask(Task):
    """Base task class for transcription tasks."""

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """Handle task failure."""
        logger.error(f"Task {task_id} failed: {exc}")
        update_task_status(task_id, "failed", error=str(exc))

    def _will_retry(self, exc) -> bool:
        """True if Celery autoretry will re-run this task for `exc`.

        Used to gate USER-FACING failure signals (in-app notification + the
        transcription.failed webhook) so they fire ONCE, on the final attempt —
        not on every retry. autoretry re-runs the whole task body, so notifying
        inside the except blocks spammed a duplicate "Transcription failed" per
        retry (up to max_retries+1 for one failed URL). Fail-safe = False
        (notify) if the request state is unavailable — better one than none.
        """
        try:
            autoretry = getattr(self, "autoretry_for", ()) or ()
            if not autoretry or not isinstance(exc, autoretry):
                return False  # not a retryable exception → this attempt is final
            return self.request.retries < (self.max_retries or 0)
        except Exception:
            return False

    def before_start(self, task_id, args, kwargs):
        """Called before task starts.

        Checks if task has been processing too long (stale) and cancels it
        if it has exceeded the stale timeout. Also records the started_at
        timestamp so the queue_monitor can detect stale tasks.
        """
        import redis

        redis_url = os.getenv("REDIS_URL", "redis://transcriber_redis:6379/0")
        client = redis.from_url(redis_url)
        
        # task_id passed to before_start is the Celery task ID, but we want the API task ID
        # which is the first argument in args
        api_task_id = args[0] if args else task_id
        task_key = f"task:{api_task_id}"


        # Get current task data
        task_data = client.hgetall(task_key)
        if task_data:
            # Check if task was cancelled before worker picked it up
            status_raw = task_data.get(b"status") or task_data.get("status")
            if status_raw:
                status_str = status_raw.decode('utf-8') if isinstance(status_raw, bytes) else status_raw
                if status_str == "cancelled":
                    logger.info(f"Task {api_task_id} was cancelled before worker started. Skipping.")
                    raise Ignore()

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
                    logger.warning(f"Task {api_task_id} is stale (started {elapsed:.0f}s ago, limit {STALE_TASK_TIMEOUT_SECONDS}s). Cancelling.")
                    update_task_status(api_task_id, "failed", error=f"Task timed out after {STALE_TASK_TIMEOUT_SECONDS // 60} minutes (stale)")
                    # Stop processing without re-queueing. (Previously this called
                    # the unbound Task.retry(), which raised TypeError instead.)
                    raise Ignore()

        # Record started_at timestamp so queue_monitor can track staleness
        client.hset(task_key, "started_at", str(time.time()))
        client.expire(task_key, 604800)

        # Get worker name from request hostname
        if hasattr(self, 'request') and self.request.hostname:
            worker_name = self.request.hostname
            update_task_status(api_task_id, "processing", step="queued", worker=worker_name)

        return super().before_start(task_id, args, kwargs)


class ProcessFileTranscriptionTask(TranscriptionTask):
    """Celery task for processing file transcription."""

    autoretry_for = (
        ProcessingError,
        NetworkError,
        DownloaderError,
        ConnectionError,
        TimeoutError,
        OSError,
    )
    max_retries = 3
    retry_backoff = 10       # 2026-07-18: was 30 → total retry cycle ~3.5 min.
    retry_backoff_max = 30   # 10/20/30s → fails (or recovers) in ~60s, so a
                             # doomed job surfaces 'failed' + its notification
                             # promptly instead of after minutes.
    retry_jitter = False

    def run(self, task_id: str, file_path: str, source_name: Optional[str], client_ip: str, user_id: str = "unknown") -> dict:
        """Execute file transcription.

        With bind=True, 'self' is automatically passed as the first argument by Celery.
        """
        start_time = time.time()
        task_groq_tokens = 0
        extracted_path = None
        reservation_id = None

        # Get worker name from request hostname (available via self)
        worker_name = self.request.hostname if hasattr(self, 'request') else os.getenv("WORKER_NAME", "unknown")

        try:
            update_task_status(task_id, "processing", step="uploading", worker=worker_name)
            logger.info(f"Processing file transcription for task {task_id} on {worker_name}")

            # Initialize services (GroqWhisperService uses GroqKeyPool internally)
            audio_extractor = AudioExtractor(settings.UPLOAD_DIR)
            whisper_service = GroqWhisperService()

            # Generate output path for WAV
            audio_path = str(settings.UPLOAD_DIR / f"{task_id}.wav")

            # Extract audio from file
            update_task_status(task_id, "processing", step="extracting")
            extracted_path = audio_extractor.extract_audio_from_file(file_path, audio_path)

            from app.services.audio_chunker import process_audio_to_chunks
            from app.services.transcript_stitcher import stitch_transcripts
            from app.services.user_service import (
                get_available_credits,
                consume_transcription_credit,
                estimate_transcription_credits_for_user,
                reserve_credits,
                release_credits,
            )

            # Pre-Process & Chunk
            update_task_status(task_id, "processing", step="chunking")
            chunks = process_audio_to_chunks(extracted_path, task_id, settings.UPLOAD_DIR)
            total_chunks = len(chunks)

            ffprobe_duration = get_media_duration_seconds(extracted_path)
            chunk_duration = get_chunk_total_duration(chunks)
            # Use the max of ffprobe and chunk-based duration to prevent under-billing
            media_duration_seconds = max(ffprobe_duration, chunk_duration)
            if chunk_duration > 0 and abs(ffprobe_duration - chunk_duration) > 60:
                logger.warning(
                    f"Duration mismatch for task {task_id}: "
                    f"ffprobe={ffprobe_duration:.0f}s, chunks={chunk_duration:.0f}s. "
                    f"Using max={media_duration_seconds:.0f}s for billing."
                )
            actual_duration_minutes = media_duration_seconds / 60.0
            estimated_credits = estimate_transcription_credits_for_user(
                user_id, actual_duration_minutes
            )
            # Reserve credits up front so two concurrent jobs from the same user
            # can't both pass this gate and then both consume at the end.
            reservation_id = reserve_credits(user_id, estimated_credits)
            if reservation_id is None:
                for c in chunks:
                    try:
                        if os.path.exists(c["file"]):
                            os.remove(c["file"])
                    except OSError:
                        pass
                raise ValueError(
                    f"Insufficient credits. This operation requires {int(estimated_credits)} "
                    f"credit(s) for ~{int(media_duration_seconds // 60)} min of audio."
                )

            transcripts = []
            
            # Loop and process
            for index, chunk in enumerate(chunks, 1):
                if check_if_cancelled(task_id):
                    logger.info(f"Task {task_id} was cancelled mid-processing. Exiting.")
                    raise Ignore()

                update_task_status(task_id, "processing", step=f"chunk {index} of {total_chunks}")
                logger.info(f"Transcribing chunk {index}/{total_chunks} for {task_id}")
                chunk_segments = whisper_service.transcribe_audio(
                    chunk["file"],
                    time_offset=chunk.get("start_offset_sec", 0.0)
                )
                transcripts.append(chunk_segments)
                # Token estimate based on total text length across segments
                chunk_text = " ".join(s["text"] for s in chunk_segments)
                task_groq_tokens += len(chunk_text) // 4

            # Stitch chunks
            update_task_status(task_id, "processing", step="stitching")
            transcript = stitch_transcripts(transcripts)

            update_task_status(task_id, "processing", step="saving")
            if not source_name:
                source_name = Path(file_path).stem

            # Clean up audio chunks and original download file
            try:
                for c in chunks:
                    if os.path.exists(c["file"]):
                        os.remove(c["file"])
                if extracted_path and os.path.exists(extracted_path):
                    os.remove(extracted_path)
                if file_path and os.path.exists(file_path):
                    os.remove(file_path)
            except OSError:
                pass

            processing_seconds = time.time() - start_time
            media_duration_int = int(round(media_duration_seconds))

            # Save to Supabase (don't fail task if Supabase is down)
            # Now that processing succeeded, deduct credits
            updated_profile, cost = consume_transcription_credit(
                user_id,
                duration_minutes=actual_duration_minutes
            )
            updated_balance = {
                "free_credits": float(updated_profile.get("free_credits", 0)),
                "trial_credits": float(updated_profile.get("trial_credits", 0)),
                "sub_credits": float(updated_profile.get("sub_credits", 0)),
                "addon_credits": float(updated_profile.get("addon_credits", 0)),
                "total_credits": float(updated_profile.get("free_credits", 0)) +
                                 float(updated_profile.get("trial_credits", 0)) +
                                 float(updated_profile.get("sub_credits", 0)) +
                                 float(updated_profile.get("addon_credits", 0))
            }

            try:
                redis_client = get_redis_client()
                from app.services.supabase_storage_service import save_transcription
                created_via = (redis_client.hget(f"task:{task_id}", "source") or b"webapp").decode("utf-8") if redis_client.hget(f"task:{task_id}", "source") else "webapp"
                save_transcription(user_id=user_id, task_id=task_id, data={
                    "source_type": "file",
                    "source_name": source_name,
                    "transcript": transcript,
                    "duration_seconds": media_duration_int,
                    "groq_tokens": task_groq_tokens,
                    "content_type": "audio",
                    "credits_cost": cost,
                    "created_via": created_via
                })
            except Exception as e:
                logger.error(f"Failed to save file transcription to Supabase: {e}")
                created_via = "webapp"

            # Update final status
            update_task_status(
                task_id,
                "completed",
                transcript=transcript,
                duration_seconds=media_duration_int,
                groq_tokens=task_groq_tokens,
                source_name=source_name,
                updated_balance=updated_balance,
                credits_cost=cost,
                created_via=created_via
            )

            logger.info(
                f"Task {task_id} completed successfully in {processing_seconds:.2f}s "
                f"(media {media_duration_int}s) with Groq: {task_groq_tokens} tokens"
            )

            # Send success notification
            try:
                from app.services.notification_service import create_notification
                create_notification(
                    user_id=user_id,
                    type="transcription",
                    title="Transcription complete",
                    message=f'"{source_name or "Your file"}" is ready to view.',
                    link=f"/transcript/{task_id}",
                )
            except Exception:
                pass

            # Deliver webhook if configured
            try:
                from app.services.webhook_service import deliver_webhook
                deliver_webhook(
                    user_id=user_id,
                    event="transcription.completed",
                    payload={
                        "task_id": task_id,
                        "source_name": source_name,
                        "transcript": transcript,
                        "duration_seconds": media_duration_int,
                        "groq_tokens": task_groq_tokens,
                    },
                )
            except Exception:
                pass

            return {
                "task_id": task_id,
                "status": "completed",
                "transcript": transcript,
                "duration_seconds": media_duration_int,
                "groq_tokens": task_groq_tokens,
                "updated_balance": updated_balance,
            }

        except ValueError as e:
            logger.error(f"Credit/validation error for task {task_id}: {e}")
            update_task_status(task_id, "failed", error=str(e))
            # Send insufficient credits notification
            try:
                from app.services.notification_service import create_notification
                create_notification(
                    user_id=user_id,
                    type="transcription",
                    title="Transcription failed",
                    message="Not enough credits. Please purchase more to continue.",
                    link="/pricing",
                    dedup_key=task_id,
                )
            except Exception:
                pass

            # Deliver webhook if configured
            try:
                from app.services.webhook_service import deliver_webhook
                deliver_webhook(
                    user_id=user_id,
                    event="transcription.failed",
                    payload={
                        "task_id": task_id,
                        "source_name": source_name,
                        "error": str(e),
                        "error_type": type(e).__name__,
                    },
                )
            except Exception:
                pass
            raise

        except (AudioExtractorError, GroqWhisperError) as e:
            logger.error(f"Processing error for task {task_id}: {e}")
            if self._will_retry(e):
                # Transient — autoretry re-runs this body. Keep the task
                # 'processing' (a 'retrying' step, NOT 'failed') so the UI never
                # shows a premature failure; the 'failed' status + notification
                # fire together on the FINAL attempt (fixed 2026-07-18).
                update_task_status(task_id, "processing",
                                   step="retrying after a temporary issue")
                raise
            update_task_status(task_id, "failed", error=str(e))
            # Send error notification to user
            try:
                from app.services.notification_service import create_notification
                create_notification(
                    user_id=user_id,
                    type="transcription",
                    title="Transcription failed",
                    message=f"Could not process your file. {str(e)[:120]}",
                    link="/transcripts",
                    dedup_key=task_id,
                )
            except Exception:
                pass

            # Deliver webhook if configured
            try:
                from app.services.webhook_service import deliver_webhook
                deliver_webhook(
                    user_id=user_id,
                    event="transcription.failed",
                    payload={
                        "task_id": task_id,
                        "source_name": source_name,
                        "error": str(e),
                        "error_type": type(e).__name__,
                    },
                )
            except Exception:
                pass
            raise

        except Exception as e:
            logger.error(f"Unexpected error for task {task_id}: {e}")
            if self._will_retry(e):
                # Transient (retryable) — defer 'failed' + notification to the
                # final attempt; show a 'retrying' step meanwhile (2026-07-18).
                update_task_status(task_id, "processing",
                                   step="retrying after a temporary issue")
                raise
            update_task_status(task_id, "failed", error=str(e))
            # Only signal the user on the FINAL attempt — retryable exceptions
            # (autoretry_for) re-run this body, so notifying/webhooking every
            # retry duplicated the "Transcription failed" (fixed 2026-07-18).
            if not self._will_retry(e):
                try:
                    from app.services.notification_service import create_notification
                    create_notification(
                        user_id=user_id,
                        type="transcription",
                        title="Transcription failed",
                        message="Something went wrong processing your file. Please try again.",
                        link="/transcripts",
                        dedup_key=task_id,
                    )
                except Exception:
                    pass

                # Deliver webhook if configured
                try:
                    from app.services.webhook_service import deliver_webhook
                    deliver_webhook(
                        user_id=user_id,
                        event="transcription.failed",
                        payload={
                            "task_id": task_id,
                            "source_name": source_name,
                            "error": str(e),
                            "error_type": type(e).__name__,
                        },
                    )
                except Exception:
                    pass
            raise

        finally:
            # Release any in-flight credit reservation (real credits, if any,
            # were already deducted by consume_transcription_credit).
            try:
                from app.services.user_service import release_credits
                release_credits(user_id, reservation_id)
            except Exception:
                pass
            # Clean up extracted audio if it exists and hasn't been cleaned up
            if extracted_path:
                try:
                    if os.path.exists(extracted_path):
                        os.remove(extracted_path)
                except OSError:
                    pass


class ProcessURLTranscriptionTask(TranscriptionTask):
    """Celery task for processing URL transcription."""

    autoretry_for = (
        ProcessingError,
        NetworkError,
        DownloaderError,
        ConnectionError,
        TimeoutError,
        OSError,
    )
    max_retries = 3
    retry_backoff = 10       # 2026-07-18: was 30 → total retry cycle ~3.5 min.
    retry_backoff_max = 30   # 10/20/30s → fails (or recovers) in ~60s, so a
                             # doomed job surfaces 'failed' + its notification
                             # promptly instead of after minutes.
    retry_jitter = False

    def run(self, task_id: str, video_url: str, canonical_id: str, source_name: Optional[str], client_ip: str, user_id: str = "unknown") -> dict:
        """Execute URL transcription.

        With bind=True, 'self' is automatically passed as the first argument by Celery.
        """
        start_time = time.time()
        task_groq_tokens = 0
        audio_path = None
        reservation_id = None

        # Get worker name from request hostname (available via self)
        worker_name = self.request.hostname if hasattr(self, 'request') else os.getenv("WORKER_NAME", "unknown")

        try:
            update_task_status(task_id, "processing", step="uploading", worker=worker_name)
            logger.info(f"Processing URL transcription for task {task_id} on {worker_name}: {video_url}")

            # Initialize services (GroqWhisperService uses GroqKeyPool internally)
            downloader = Downloader(settings.UPLOAD_DIR)
            whisper_service = GroqWhisperService()

            from app.services.audio_chunker import process_audio_to_chunks
            from app.services.transcript_stitcher import stitch_transcripts
            from app.services.user_service import (
                get_available_credits,
                consume_transcription_credit,
                estimate_transcription_credits_for_user,
                reserve_credits,
                release_credits,
            )

            # ── Captions-first: if the video has HUMAN (manual) captions, use them
            # directly — no proxy, no media download, no Whisper. Auto-generated
            # captions are NOT used (fetch_manual_captions ignores them), so those
            # fall through to the download+transcribe path below. ──
            update_task_status(task_id, "processing", step="downloading", worker=worker_name)
            caption_result = downloader.fetch_manual_captions(video_url, task_id=task_id)

            chunks = []
            total_chunks = 0
            transcript = None
            transcript_source = "whisper"

            if caption_result is not None:
                # ── Caption path ──
                caption_transcript, video_title, caption_duration = caption_result
                transcript = caption_transcript
                transcript_source = "captions"
                if not source_name:
                    source_name = video_title
                media_duration_seconds = float(caption_duration or 0.0)
                actual_duration_minutes = media_duration_seconds / 60.0
                estimated_credits = estimate_transcription_credits_for_user(
                    user_id, actual_duration_minutes
                )
                reservation_id = reserve_credits(user_id, estimated_credits)
                if reservation_id is None:
                    raise ValueError(
                        f"Insufficient credits. This operation requires {int(estimated_credits)} "
                        f"credit(s) for ~{int(media_duration_seconds // 60)} min of audio."
                    )
                logger.info(f"Task {task_id}: transcript from manual captions "
                            f"(~{int(media_duration_seconds)}s), skipping download/Whisper")
            else:
                # ── Download + Whisper path (no manual captions) ──
                # Public YouTube downloads use anonymous default clients with
                # web_embedded excluded. The proxy is optional; HTTP 403 can
                # also mean a client/token incompatibility, not a dead tunnel.
                try:
                    # Reuse the title the caption probe already fetched (avoids a
                    # redundant yt-dlp extraction just to name the file).
                    audio_path, video_title = downloader.download_audio_from_url(
                        video_url, task_id=task_id, title=downloader.last_probed_title
                    )
                except NetworkError as e:
                    logger.error(f"Task {task_id}: URL download failed: {e}")
                    raise DownloaderError(
                        "We couldn't fetch this video right now (system issue). "
                        "Please try again later, or upload the file directly."
                    )

                # Use video title as source_name if not provided
                if not source_name:
                    source_name = video_title

                # Pre-Process & Chunk
                update_task_status(task_id, "processing", step="chunking")
                chunks = process_audio_to_chunks(audio_path, task_id, settings.UPLOAD_DIR)
                total_chunks = len(chunks)

                ffprobe_duration = get_media_duration_seconds(audio_path)
                chunk_duration = get_chunk_total_duration(chunks)
                # Use the max of ffprobe and chunk-based duration to prevent under-billing
                media_duration_seconds = max(ffprobe_duration, chunk_duration)
                if chunk_duration > 0 and abs(ffprobe_duration - chunk_duration) > 60:
                    logger.warning(
                        f"Duration mismatch for task {task_id}: "
                        f"ffprobe={ffprobe_duration:.0f}s, chunks={chunk_duration:.0f}s. "
                        f"Using max={media_duration_seconds:.0f}s for billing."
                    )
                actual_duration_minutes = media_duration_seconds / 60.0
                estimated_credits = estimate_transcription_credits_for_user(
                    user_id, actual_duration_minutes
                )
                # Reserve credits up front so two concurrent jobs from the same user
                # can't both pass this gate and then both consume at the end.
                reservation_id = reserve_credits(user_id, estimated_credits)
                if reservation_id is None:
                    for c in chunks:
                        try:
                            if os.path.exists(c["file"]):
                                os.remove(c["file"])
                        except OSError:
                            pass
                    raise ValueError(
                        f"Insufficient credits. This operation requires {int(estimated_credits)} "
                        f"credit(s) for ~{int(media_duration_seconds // 60)} min of audio."
                    )

            # Transcribe via Whisper only on the download path. On the caption
            # path `transcript` is already set and there are no chunks to process.
            if transcript_source != "captions":
                transcripts = []

                # Loop and process
                for index, chunk in enumerate(chunks, 1):
                    if check_if_cancelled(task_id):
                        logger.info(f"Task {task_id} was cancelled mid-processing. Exiting.")
                        raise Ignore()

                    update_task_status(task_id, "processing", step=f"chunk {index} of {total_chunks}")
                    logger.info(f"Transcribing chunk {index}/{total_chunks} for {task_id}")
                    chunk_segments = whisper_service.transcribe_audio(
                        chunk["file"],
                        time_offset=chunk.get("start_offset_sec", 0.0)
                    )
                    transcripts.append(chunk_segments)
                    chunk_text = " ".join(s["text"] for s in chunk_segments)
                    task_groq_tokens += len(chunk_text) // 4

                # Stitch chunks
                update_task_status(task_id, "processing", step="stitching")
                transcript = stitch_transcripts(transcripts)

            update_task_status(task_id, "processing", step="saving")

            # Clean up audio chunks and original download file (download path only)
            try:
                for c in chunks:
                    if os.path.exists(c["file"]):
                        os.remove(c["file"])
                if audio_path and os.path.exists(audio_path):
                    os.remove(audio_path)
            except OSError:
                pass

            processing_seconds = time.time() - start_time
            media_duration_int = int(round(media_duration_seconds))

            # Now that processing succeeded, deduct credits
            updated_profile, cost = consume_transcription_credit(
                user_id,
                duration_minutes=actual_duration_minutes
            )
            updated_balance = {
                "free_credits": float(updated_profile.get("free_credits", 0)),
                "trial_credits": float(updated_profile.get("trial_credits", 0)),
                "sub_credits": float(updated_profile.get("sub_credits", 0)),
                "addon_credits": float(updated_profile.get("addon_credits", 0)),
                "total_credits": float(updated_profile.get("free_credits", 0)) +
                                 float(updated_profile.get("trial_credits", 0)) +
                                 float(updated_profile.get("sub_credits", 0)) +
                                 float(updated_profile.get("addon_credits", 0))
            }

            # Save to Supabase (don't fail task if Supabase is down)
            try:
                redis_client = get_redis_client()
                from app.services.supabase_storage_service import save_transcription, save_url_cache
                created_via = (redis_client.hget(f"task:{task_id}", "source") or b"webapp").decode("utf-8") if redis_client.hget(f"task:{task_id}", "source") else "webapp"
                
                # Save transcription to user's records
                save_transcription(user_id=user_id, task_id=task_id, data={
                    "source_type": "url",
                    "source_name": source_name,
                    "source_url": video_url,
                    "transcript": transcript,
                    "duration_seconds": media_duration_int,
                    "groq_tokens": task_groq_tokens,
                    "content_type": "video",
                    "credits_cost": cost,
                    "created_via": created_via
                })
                # Also save to URL cache for future reuse caching against the canonical ID
                save_url_cache(source_url=canonical_id, data={
                    "transcript": transcript,
                    "duration_seconds": media_duration_int,
                    "groq_tokens": task_groq_tokens,
                    "source_name": source_name,
                    "content_type": "video"
                })

                try:
                    redis_client = get_redis_client()
                    redis_client.delete(f"url_processing:{canonical_id}")
                    logger.info(f"Cleared Redis processing lock for {canonical_id}")
                except Exception as e:
                    logger.warning(f"Failed to clear Redis processing lock: {e}")

            except Exception as e:
                logger.error(f"Failed to save URL transcription to Supabase: {e}")
                created_via = "webapp"

            # Update final status
            update_task_status(
                task_id,
                "completed",
                transcript=transcript,
                duration_seconds=media_duration_int,
                groq_tokens=task_groq_tokens,
                source_name=source_name,
                updated_balance=updated_balance,
                credits_cost=cost,
                created_via=created_via,
                canonical_video_id=canonical_id
            )

            logger.info(
                f"Task {task_id} completed successfully in {processing_seconds:.2f}s "
                f"(media {media_duration_int}s) with Groq: {task_groq_tokens} tokens"
            )

            # Send success notification
            try:
                from app.services.notification_service import create_notification
                create_notification(
                    user_id=user_id,
                    type="transcription",
                    title="Transcription complete",
                    message=f'"{source_name or "Your video"}" is ready to view.',
                    link=f"/transcript/{task_id}",
                )
            except Exception:
                pass

            # Deliver webhook if configured
            try:
                from app.services.webhook_service import deliver_webhook
                deliver_webhook(
                    user_id=user_id,
                    event="transcription.completed",
                    payload={
                        "task_id": task_id,
                        "source_name": source_name,
                        "source_url": video_url,
                        "transcript": transcript,
                        "duration_seconds": media_duration_int,
                        "groq_tokens": task_groq_tokens,
                    },
                )
            except Exception:
                pass

            return {
                "task_id": task_id,
                "status": "completed",
                "transcript": transcript,
                "duration_seconds": media_duration_int,
                "groq_tokens": task_groq_tokens,
                "updated_balance": updated_balance,
            }

        except ValueError as e:
            logger.error(f"Credit/validation error for task {task_id}: {e}")
            update_task_status(task_id, "failed", error=str(e))
            # Send insufficient credits notification
            try:
                from app.services.notification_service import create_notification
                create_notification(
                    user_id=user_id,
                    type="transcription",
                    title="Transcription failed",
                    message="Not enough credits. Please purchase more to continue.",
                    link="/pricing",
                    dedup_key=task_id,
                )
            except Exception:
                pass

            # Deliver webhook if configured
            try:
                from app.services.webhook_service import deliver_webhook
                deliver_webhook(
                    user_id=user_id,
                    event="transcription.failed",
                    payload={
                        "task_id": task_id,
                        "source_name": source_name,
                        "error": str(e),
                        "error_type": type(e).__name__,
                    },
                )
            except Exception:
                pass
            raise

        except (DownloaderError, GroqWhisperError) as e:
            logger.error(f"Processing error for task {task_id}: {e}")
            if self._will_retry(e):
                # Transient — autoretry re-runs this body. Keep the task
                # 'processing' (a 'retrying' step, NOT 'failed') so the UI never
                # shows a premature failure; the 'failed' status + notification
                # fire together on the FINAL attempt (fixed 2026-07-18).
                update_task_status(task_id, "processing",
                                   step="retrying after a temporary issue")
                raise
            update_task_status(task_id, "failed", error=str(e))
            # Only signal the user on the FINAL attempt — autoretry re-runs this
            # whole body, so notifying/webhooking on every retry duplicated the
            # "Transcription failed" notification (fixed 2026-07-18).
            if not self._will_retry(e):
                try:
                    from app.services.notification_service import create_notification
                    create_notification(
                        user_id=user_id,
                        type="transcription",
                        title="Transcription failed",
                        message=f"Could not process \"{source_name or 'your video'}\". {str(e)[:120]}",
                        link="/transcripts",
                        dedup_key=task_id,
                    )
                except Exception:
                    pass

                # Deliver webhook if configured
                try:
                    from app.services.webhook_service import deliver_webhook
                    deliver_webhook(
                        user_id=user_id,
                        event="transcription.failed",
                        payload={
                            "task_id": task_id,
                            "source_name": source_name,
                            "source_url": video_url,
                            "error": str(e),
                            "error_type": type(e).__name__,
                        },
                    )
                except Exception:
                    pass
            raise

        except Exception as e:
            logger.error(f"Unexpected error for task {task_id}: {e}")
            if self._will_retry(e):
                # Transient (retryable) — defer 'failed' + notification to the
                # final attempt; show a 'retrying' step meanwhile (2026-07-18).
                update_task_status(task_id, "processing",
                                   step="retrying after a temporary issue")
                raise
            update_task_status(task_id, "failed", error=str(e))
            # Final-attempt-only (see note above) — retryable exceptions in
            # autoretry_for land here too.
            if not self._will_retry(e):
                try:
                    from app.services.notification_service import create_notification
                    create_notification(
                        user_id=user_id,
                        type="transcription",
                        title="Transcription failed",
                        message=f"Something went wrong with \"{source_name or 'your video'}\". Please try again.",
                        link="/transcripts",
                        dedup_key=task_id,
                    )
                except Exception:
                    pass

                # Deliver webhook if configured
                try:
                    from app.services.webhook_service import deliver_webhook
                    deliver_webhook(
                        user_id=user_id,
                        event="transcription.failed",
                        payload={
                            "task_id": task_id,
                            "source_name": source_name,
                            "source_url": video_url,
                            "error": str(e),
                            "error_type": type(e).__name__,
                        },
                    )
                except Exception:
                    pass
            raise

        finally:
            # Release any in-flight credit reservation (real credits, if any,
            # were already deducted by consume_transcription_credit).
            try:
                from app.services.user_service import release_credits
                release_credits(user_id, reservation_id)
            except Exception:
                pass
            # Clean up audio file if it exists
            if audio_path:
                try:
                    if os.path.exists(audio_path):
                        os.remove(audio_path)
                except OSError:
                    pass


# Import celery_app from the factory module to avoid circular imports
from app.celery_app import celery_app

class DownloadAndProcessR2FileTask(TranscriptionTask):
    """Celery task to download a file from R2 and enqueue processing."""
    
    # Retries for R2 download issues
    autoretry_for = (DownloaderError, ConnectionError, TimeoutError, OSError)
    max_retries = 3
    retry_backoff = 10       # 2026-07-18: was 30 → total retry cycle ~3.5 min.
    retry_backoff_max = 30   # 10/20/30s → fails (or recovers) in ~60s, so a
                             # doomed job surfaces 'failed' + its notification
                             # promptly instead of after minutes.
    
    def run(self, task_id: str, object_key: str, source_name: Optional[str], client_ip: str, user_id: str = "unknown") -> dict:
        from app.services.r2_service import download_from_r2, delete_from_r2
        from app.config import settings
        import logging
        import os
        
        logger = logging.getLogger(__name__)
        
        filename = object_key.split("_", 1)[-1] if "_" in object_key else "upload.tmp"
        local_path = settings.UPLOAD_DIR / f"{task_id}_{filename}"
        
        def _notify_upload_failed(exc: Exception, message: str):
            """One accurate failure notification for the user (this task used to
            fail SILENTLY — status flipped to 'failed' but no toast, unlike the
            file/URL paths). Gated to the final attempt (autoretry re-runs this
            body) and dedup'd on task_id so it can never double-fire."""
            if self._will_retry(exc):
                return
            try:
                from app.services.notification_service import create_notification
                create_notification(
                    user_id=user_id,
                    type="transcription",
                    title="Transcription failed",
                    message=message,
                    link="/transcripts",
                    dedup_key=task_id,
                )
            except Exception:
                pass

        # Block 1: Download only
        try:
            logger.info(f"Downloading R2 object {object_key} to {local_path}")
            download_from_r2(object_key, str(local_path))
            logger.info(f"Successfully downloaded {object_key} to {local_path}")
        except Exception as e:
            logger.error(f"Failed to download from R2 for task {task_id}: {e}")
            if self._will_retry(e):
                update_task_status(task_id, "processing",
                                   step="retrying after a temporary issue")
                raise
            update_task_status(task_id, "failed", error=f"Failed to download file from storage: {e}")
            _notify_upload_failed(
                e,
                f"Could not process \"{source_name or 'your upload'}\". "
                "We couldn't retrieve your uploaded file (system issue). Please try again."
            )
            raise

        # Block 2: Delete from R2 — failure here is non-fatal, file is already on disk
        try:
            delete_from_r2(object_key)
            logger.info(f"Deleted {object_key} from R2")
        except Exception as e:
            logger.warning(f"Failed to delete {object_key} from R2 (non-fatal, file already on disk): {e}")
            # Do NOT raise — local file is ready, processing must continue

        try:
            process_file_task.apply_async(args=[task_id, str(local_path), source_name, client_ip, user_id])
        except Exception as e:
            logger.error(f"Failed to enqueue process_file_task for {task_id}: {e}")
            if self._will_retry(e):
                update_task_status(task_id, "processing",
                                   step="retrying after a temporary issue")
                raise
            update_task_status(task_id, "failed", error="Failed to queue transcription job. Please try again.")
            _notify_upload_failed(
                e,
                f"Could not process \"{source_name or 'your upload'}\". "
                "We couldn't queue your transcription (system issue). Please try again."
            )
            raise

        return {"status": "downloaded_and_queued"}

# Create Celery tasks using proper task classes
process_file_task = celery_app.register_task(ProcessFileTranscriptionTask())
process_url_task = celery_app.register_task(ProcessURLTranscriptionTask())
download_and_process_r2_file = celery_app.register_task(DownloadAndProcessR2FileTask())


# ─── Periodic Maintenance Tasks ───────────────────────────────────────────────


# ─── Hermes bug-report analysis ─────────────────────────────────────────────
from app.services.supabase_client import get_supabase_client
from app.services.hermes_context import build_context, build_data_tools
from app.services.telegram_service import send_report
from hermes import analyze as hermes_analyze
from hermes.storage import read_screenshot


def _run_analyze_bug_report(report_id: str) -> None:
    client = get_supabase_client()
    res = client.table("bug_reports").select("*").eq("id", report_id).execute()
    if not res.data:
        return
    report = res.data[0]
    client.table("bug_reports").update({"status": "analyzing"}).eq("id", report_id).execute()
    try:
        context = build_context(report)
        tools = build_data_tools(report["user_id"])
        findings = hermes_analyze(context, tools, report_id=report_id, user_id=report["user_id"])
        screenshot = read_screenshot(report.get("screenshot_path"))
        message_id = send_report(report, findings, screenshot)
        client.table("bug_reports").update({
            "status": "analyzed",
            "severity": findings.get("severity"),
            "hermes": findings,
            "hermes_episode_id": findings.get("episode_id") or None,
            "telegram_message_id": message_id,
        }).eq("id", report_id).execute()
    except Exception as e:
        logger.error(f"analyze_bug_report failed for {report_id}: {e}")
        client.table("bug_reports").update({"status": "failed"}).eq("id", report_id).execute()
        # Degraded notification so the operator is never blind.
        try:
            send_report(report, {"severity": "medium", "root_cause": "Hermes could not analyze.",
                                 "suggestion": "Review manually.", "summary": str(e)[:200]})
        except Exception:
            pass


@celery_app.task(name="app.worker.tasks.analyze_bug_report")
def analyze_bug_report(report_id: str):
    _run_analyze_bug_report(report_id)


# ─── Hermes sentry (proactive health monitoring) ────────────────────────────
from hermes.sentry import run_sweep as _sentry_sweep, run_digest as _sentry_digest


@celery_app.task(name="app.worker.tasks.hermes_sentry_sweep")
def hermes_sentry_sweep():
    _sentry_sweep()


@celery_app.task(name="app.worker.tasks.hermes_sentry_digest")
def hermes_sentry_digest():
    _sentry_digest()


@celery_app.task(name="app.worker.tasks.sweep_stranded_uploads")
def sweep_stranded_uploads():
    """Every 10 min: fail uploads that were started and never finished.

    A task is created when the browser BEGINS uploading, so a closed tab leaves
    it pending forever — the user watched a job that would never finish and
    never fail, and Hermes paged about it every 30 minutes for a week.
    """
    from app.services.upload_sweeper import sweep_stranded_uploads as _sweep
    return _sweep()


@celery_app.task(name="app.worker.tasks.run_dependency_canary")
def run_dependency_canary():
    """Every 30 min: actually call every external dependency and see if it answers.

    Catches the class of failure that is otherwise invisible — a model retired,
    a key revoked, an endpoint renamed — because the calling code swallows the
    error and the feature just stops working while looking healthy. That is not
    hypothetical: ministral-3:8b was retired and it took 13 days to notice.
    """
    from app.services.dependency_canary import run_canary
    return run_canary()


@celery_app.task(name="app.worker.tasks.reconcile_dodo_payments")
def reconcile_dodo_payments():
    """Hourly: ask Dodo what it billed and repair anything we never recorded.

    The one money path with no other self-healing. Webhook retries are finite,
    so an outage that outlasts them loses the event permanently — and a payment
    that never arrived leaves no row for any alert or dashboard to notice.
    Safe to run alongside a late webhook: the UNIQUE constraint on
    payments.provider_session_id makes the database the referee, so the two
    channels cannot both credit (see the service docstring).
    """
    from app.services.payment_reconciliation_service import run_reconciliation
    return run_reconciliation()


@celery_app.task(name="app.worker.tasks.expire_lapsed_subscriptions")
def expire_lapsed_subscriptions():
    """Nightly: drop every paid tier that is more than the grace period past its
    renewal date, whether or not the user has been back.

    The read-time expiry in normalize_profile_row already gates ACCESS correctly,
    so nobody gets free service either way. What it cannot do is fix a row nobody
    reads: on 2026-09-06 that left 15 accounts stale, one 35 days past renewal,
    quietly overstating the paid base in every count and admin view. This closes
    that gap on a schedule.
    """
    from app.services.user_service import expire_lapsed_subscriptions as run
    return run()


@celery_app.task(name="app.worker.tasks.refresh_coaching_tips")
def refresh_coaching_tips():
    """Daily: distill curated coaching URLs into technique tips (Redis cache)."""
    from app.services.coaching_tips_service import refresh_all
    return refresh_all()


@celery_app.task(name="app.worker.tasks.sweep_stale_live_sessions")
def sweep_stale_live_sessions():
    """Every 60s: finalize live sessions that dropped and were never resumed,
    so their transcript is saved instead of expiring from Redis."""
    from app.services.live_transcription_service import sweep_stale_live_sessions as _sweep
    return _sweep()


@celery_app.task(name="app.worker.tasks.sweep_stale_voice_api_sessions")
def sweep_stale_voice_api_sessions():
    """Every 60s: auto-end public-API Voice AI sessions abandoned past the
    idle grace window — billed and saved exactly as if /end had been called."""
    from app.services.voice_api_service import sweep_stale_voice_api_sessions as _sweep
    return _sweep()


@celery_app.task(name="app.worker.tasks.sweep_stale_chat_sessions")
def sweep_stale_chat_sessions():
    """Every 5 min: finalise in-app chats abandoned past the idle window.

    People close the tab rather than clicking End, so this — not the client — is
    the reliable end-of-conversation signal, and it is what gets the transcript
    into Transcripts.
    """
    from app.services.inapp_chat_service import sweep_stale_chat_sessions as _sweep
    return _sweep()


@celery_app.task(name="app.worker.tasks.deliver_voice_chat_webhook")
def deliver_voice_chat_webhook(user_id: str, payload: dict):
    """POST a finished Voice/Chat AI conversation to the user's webhook.

    Runs on a worker rather than inline: conversations are saved from the
    WebSocket handler's teardown and from the widget's unload beacon, and a slow
    or hanging customer endpoint must never delay closing a session.
    """
    try:
        from app.services.webhook_service import deliver_webhook
        return deliver_webhook(user_id, "voice_chat.saved", payload)
    except Exception as e:
        logger.warning(f"[VoiceChatWebhook] delivery failed for {user_id}: {e}")
        return False


@celery_app.task(name="app.worker.tasks.sweep_stale_widget_sessions")
def sweep_stale_widget_sessions():
    """Every 5 min: close abandoned support-widget conversations.

    A chat visitor closes the tab rather than clicking anything, so the unload
    beacon is unreliable and this is the real end-of-session signal: it persists
    the conversation when (and only when) the owner opted into storage, then
    deletes the Redis traces.
    """
    from app.services.widget_service import sweep_stale_widget_sessions as _sweep
    return _sweep()


@celery_app.task(name="app.worker.tasks.sweep_stale_messenger_threads")
def sweep_stale_messenger_threads():
    """Every 5 min: persist Messenger conversations that have gone quiet.

    A Messenger visitor never says goodbye — they simply stop replying — so
    idleness is the only end-of-conversation signal there is. Writes a
    transcript when (and only when) the Page owner opted into storage.
    """
    from app.services.messenger_service import sweep_stale_threads
    return sweep_stale_threads()


@celery_app.task(name="app.worker.tasks.send_subscription_ended_email")
def send_subscription_ended_email(email: str, name: str, plan_label: str, reason: str):
    """Send the 'your plan ended — you're on Free' email off the request path.

    Enqueued by user_service.emit_subscription_ended_notice from the Dodo
    expired/failed webhook AND the lazy-expiry, so a lapse that never hits a
    webhook (e.g. a grandfathered pass expiring) still notifies the user.
    """
    try:
        import asyncio
        from app.services.email_service import send_subscription_ended_email as _send
        asyncio.run(_send(email, name, plan_label, reason))
    except Exception as e:
        logger.error(f"[billing] subscription-ended email failed for {email}: {e}")


@celery_app.task(name="app.worker.tasks.send_password_reset_email")
def send_password_reset_email(email: str, redirect_to: str):
    """F-5: send a Supabase password-reset email, off the request path.

    /auth/forgot-password enqueues this and returns immediately, so the HTTP
    response time is identical whether or not the account exists (the previous
    inline Supabase call leaked existence via a ~680ms timing difference).

    Supabase already no-ops for a nonexistent address; any error here is
    swallowed (logged) because the user has already been given the generic
    "if an account exists…" reply and must never learn the outcome.
    """
    try:
        from app.services.supabase_client import get_auth_client
        get_auth_client().auth.reset_password_for_email(
            email, {"redirect_to": redirect_to}
        )
    except Exception as e:
        logger.error(f"[auth] Async password-reset send failed: {e}")


@celery_app.task(name="app.worker.tasks.flush_pending_bookings")
def flush_pending_bookings():
    """Deliver bookings held while the calendar provider was unreachable.

    Someone was told their slot is reserved and their confirmation is coming.
    This is the thing that keeps that promise, so it must never raise: a task
    that dies takes the whole queue with it until someone notices.
    """
    try:
        from app.services.pending_booking_flush import flush
        return flush()
    except Exception as e:
        logger.error(f"[Pending] flush task failed: {e}")
        return {"errored": True}
