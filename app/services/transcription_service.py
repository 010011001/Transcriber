"""Transcription service for handling file and URL transcription requests."""
import logging
import os
import uuid
from pathlib import Path
from typing import Optional, Dict, Any
import redis
import asyncio
import random
from datetime import datetime, timezone

from app.config import settings
from app.models import TaskStatus, ProcessAction
from app.services.ollama_processor import OllamaProcessor
from app.services.queue_monitor import is_queue_full
from app.services.exceptions import (
    ValidationError,
    ServiceUnavailableError,
    ProcessingError,
    NetworkError,
    StorageError,
)
import subprocess
import hashlib

logger = logging.getLogger(__name__)

# Per-user concurrent service limits by tier (2026-07-16 redesign).
# "Services" = in-flight file/URL transcriptions + active live sessions.
# Trial users carry tier 'free' → limit 1 by design. Quantities live in
# the tier matrix (app/services/tiers.py).
from app.services.tiers import TIER_MATRIX as _TIER_MATRIX

TIER_CONCURRENT_LIMITS = {
    tier: row["concurrent"] for tier, row in _TIER_MATRIX.items()
}


def get_user_active_task_count(user_id: str) -> int:
    """Return number of currently processing/pending tasks for a user.

    Reads the user_tasks:{user_id} index (O(own tasks)) instead of scanning
    every task:* hash in Redis — this runs on EVERY file/URL submission as
    the concurrency gate, so it must not walk the whole keyspace.
    """
    try:
        from app.services.redis_service import iter_user_task_hashes
        return sum(
            1 for _, fields in iter_user_task_hashes(user_id)
            if fields.get("status") in ("pending", "processing")
        )
    except Exception as e:
        logger.warning(f"Failed to check active task count for {user_id}: {e}")
        return 0  # fail open — don't block on count failure


def get_user_active_service_count(user_id: str) -> int:
    """In-flight file/URL tasks PLUS active live sessions — the 'concurrent
    services' number the pricing page promises (1/2/3/7 by tier)."""
    count = get_user_active_task_count(user_id)
    try:
        from app.services.live_transcription_service import get_user_active_session
        if get_user_active_session(user_id):
            count += 1
    except Exception as e:
        logger.warning(f"Failed to count live session for {user_id}: {e}")
    return count


def check_concurrent_limit(user_id: str, tier: str) -> None:
    """Raise ValueError if user has hit their concurrent service limit.

    Limits by tier (2026-07-16):
        free/trial → 1 · starter → 2 · creator → 3 · pro → 7
    """
    limit = TIER_CONCURRENT_LIMITS.get(tier, 1)
    active = get_user_active_service_count(user_id)
    if active >= limit:
        raise ValueError(
            f"You have {active} service{'s' if active > 1 else ''} already "
            f"running. Your {tier.capitalize()} plan allows {limit} concurrent "
            f"service{'s' if limit > 1 else ''} at a time. "
            f"Please wait for one to complete before submitting another."
        )


# Query parameters that identify a SHARE, not a video. Left in the cache key they
# defeat deduplication entirely — ?si= is regenerated every time YouTube's share
# button is pressed, so two people sending the same video never match, and
# neither do two pastes by the same person.
_TRACKING_PARAMS = frozenset({
    "si", "feature", "pp", "utm_source", "utm_medium", "utm_campaign",
    "utm_term", "utm_content", "gclid", "fbclid", "ref", "ref_src",
})


def _normalise_url_for_key(url: str) -> str:
    """Reduce a URL to something stable enough to use as a cache key.

    Drops share/tracking parameters, lowercases the host (but NOT the path or
    query values — YouTube IDs are case-sensitive, and lowercasing them was
    already wrong), and sorts what remains so parameter order cannot fork the
    key. Deliberately conservative: a parameter not on the list is kept, because
    dropping a meaningful one would serve the wrong transcript.
    """
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

    try:
        parts = urlsplit(url.strip())
        kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                if k.lower() not in _TRACKING_PARAMS]
        kept.sort()
        return urlunsplit((
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path.rstrip("/"),
            urlencode(kept),
            "",  # fragment never identifies the media
        ))
    except Exception:
        return url.strip()


def extract_video_id(url: str) -> str:
    """Use yt-dlp to extract precisely the core video ID before interacting with the cache.

    Results are cached in Redis so the same URL always returns the same canonical_id,
    even if yt-dlp fails on subsequent calls (e.g., rate limiting).
    """
    from app.services.redis_service import get_redis_client

    # Deterministic cache key based on normalized URL.
    #
    # NOTE THE :v2: NAMESPACE. Until 2026-08-19 this lookup ran yt-dlp without
    # the proxy, so YouTube answered "Sign in to confirm you're not a bot" from
    # the datacenter IP, extraction always failed, and the SHA256 fallback below
    # was cached here for 30 days. Fixing the extraction alone would have kept
    # serving those poisoned entries until they aged out (15 of 16 live keys held
    # a hash rather than a video ID). v3 retires a second poisoning, from the
    # player-client pin briefly being applied to this call. Bumping retires them
    # without touching production data; the old keys expire on their own.
    url_key = hashlib.sha256(_normalise_url_for_key(url).encode()).hexdigest()
    redis_cache_key = f"video_id_map:v3:{url_key}"

    # Check Redis cache first — if we've already resolved this URL, reuse it
    try:
        redis_client = get_redis_client()
        cached_id = redis_client.get(redis_cache_key)
        if cached_id:
            resolved = cached_id.decode() if isinstance(cached_id, bytes) else cached_id
            redis_client.expire(redis_cache_key, 2592000)
            logger.info(f"Video ID cache hit: {resolved} for {url}")
            return resolved
    except Exception as e:
        logger.warning(f"Redis video_id cache check failed: {e}")
        redis_client = None

    # Try yt-dlp extraction
    try:
        # Proxy + cookies are NOT optional here, they are what makes this work.
        # Every yt-dlp call in downloader.py routes through the residential proxy
        # because YouTube refuses datacenter IPs; this one was missed, so it
        # failed on every YouTube URL and fell through to the hash below.
        #
        # NO PLAYER-CLIENT PIN. It belongs on the media download, where the
        # default client's URLs need a PO Token and 403; here it breaks the call
        # outright. `--print id` still runs format selection, and the pinned
        # clients expose no matching format, so yt-dlp exits 1 with "Requested
        # format is not available" — measured on 2026-08-20 against four videos,
        # all four failed with the pin and all four returned their ID without it.
        # Adding the pin here (same day) is what put fresh sha256 keys back into
        # url_cache after the proxy fix had started producing real video IDs.
        from app.services.downloader import Downloader
        result = subprocess.run(
            [
                "yt-dlp",
                *Downloader._proxy_args(),
                *Downloader._cookies_args(),
                "--print", "id", "--quiet", "--no-warnings", url,
            ],
            capture_output=True, text=True, check=True, timeout=120
        )
        extracted_id = result.stdout.strip()
        if extracted_id:
            logger.info(f"Extracted clean video ID: {extracted_id} for {url}")
            # Cache for 30 days
            try:
                if redis_client:
                    redis_client.setex(redis_cache_key, 2592000, extracted_id)
            except Exception:
                pass
            return extracted_id
    except Exception as e:
        logger.warning(f"Failed to extract video ID with yt-dlp for {url}: {e}")

    # Fallback to SHA256 hash of the NORMALISED URL. Hashing the raw string made
    # the fallback useless for deduplication: YouTube appends a per-share ?si=
    # tag, so the same video shared twice produced two different hashes and could
    # never match. See _normalise_url_for_key.
    url_hash = hashlib.sha256(_normalise_url_for_key(url).encode()).hexdigest()
    logger.info(f"SHA256 fallback used for {url}: {url_hash}")
    # Cache the FALLBACK briefly, not for 30 days like a real ID.
    #
    # Extraction fails transiently — a slow proxy, a YouTube hiccup, a bad flag.
    # Caching that failure for a month meant one bad moment permanently keyed a
    # video by a hash that can never match another paste of it, and the only cure
    # was waiting out the TTL. Ten minutes is long enough to stop a retry storm
    # re-running yt-dlp, short enough that the next attempt can get it right.
    try:
        if redis_client:
            redis_client.setex(redis_cache_key, 600, url_hash)
    except Exception:
        pass
    return url_hash


def get_ollama_processor() -> OllamaProcessor:
    """Get Ollama processor instance."""
    return OllamaProcessor()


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
        "created_at": str(datetime.now(timezone.utc).timestamp()),
        "completed_at": "",
        "duration_seconds": "",
        "groq_tokens": "0",
        "ollama_tokens": "0",
        "source_name": source_name or "",
        "user_id": user_id or "",
    })
    # Set expiry to 7 days
    redis_client.expire(task_key, 604800)
    from app.services.redis_service import sync_inflight, register_user_task
    sync_inflight(redis_client, task_id, TaskStatus.PENDING.value)
    register_user_task(redis_client, user_id, task_id)


import time
from fastapi import BackgroundTasks

def simulate_processing_delay(task_id: str, video_url: str, cached_data: dict, user_id: str, source_name: Optional[str]):
    """Simulate a realistic processing delay for cached URL requests."""
    from app.services.supabase_storage_service import save_transcription, increment_url_cache_hit
    from app.services.redis_service import update_task
    from app.services.user_service import consume_transcription_credit
    from app.services.transcript_stitcher import segments_to_plain_text
    from datetime import datetime, timezone

    # Clean once, reuse everywhere
    clean_transcript = segments_to_plain_text(cached_data.get("transcript", ""))
    
    try:
        # Step 1: Uploading ~ 0.5s to 1s
        update_task(task_id, status="processing", step="uploading")
        time.sleep(random.uniform(0.5, 1.0))
        
        # Step 2: Downloading ~ 2s to 4s
        update_task(task_id, status="processing", step="downloading")
        time.sleep(random.uniform(2.0, 4.0))
        
        # Step 3: Transcribing ~ 4s to 8s
        update_task(task_id, status="processing", step="transcribing")
        time.sleep(random.uniform(4.0, 8.0))
        
        # Step 4: Saving ~ 1s
        update_task(task_id, status="processing", step="saving")
        time.sleep(random.uniform(0.5, 1.5))

        # Deduct credits based on duration
        duration_seconds = cached_data.get("duration_seconds", 0)
        if not duration_seconds or duration_seconds <= 0:
            logger.warning(
                f"Cache hit for task {task_id} has invalid duration_seconds={duration_seconds}. "
                "Credit deduction will use 1 minute fallback — may under-bill."
            )
        duration_minutes = duration_seconds / 60 if duration_seconds > 0 else 1

        try:
            updated_profile, cost = consume_transcription_credit(user_id, duration_minutes=duration_minutes)
            # 2026-07-16 pool model — the cached-URL fast path still read the
            # retired basic/pro pools, so it always reported a 0 balance.
            updated_balance = {
                "free_credits": float(updated_profile.get("free_credits", 0)),
                "trial_credits": float(updated_profile.get("trial_credits", 0)),
                "sub_credits": float(updated_profile.get("sub_credits", 0)),
                "addon_credits": float(updated_profile.get("addon_credits", 0)),
                "total_credits": float(updated_profile.get("free_credits", 0)) +
                                 float(updated_profile.get("trial_credits", 0)) +
                                 float(updated_profile.get("sub_credits", 0)) +
                                 float(updated_profile.get("addon_credits", 0)),
            }
        except ValueError as e:
            # Insufficient credits — fail the task
            update_task(task_id, status="failed", error=str(e))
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
            return
        
        # Save to Supabase
        save_transcription(user_id=user_id, task_id=task_id, data={
            "source_type": "url",
            "source_name": source_name or cached_data.get("source_name", ""),
            "source_url": video_url,
            "transcript": clean_transcript,
            "from_cache": True,
            "duration_seconds": cached_data.get("duration_seconds", 0),
            "groq_tokens": cached_data.get("groq_tokens", 0),
            "content_type": cached_data.get("content_type", "video"),
            "credits_cost": cost,
        })
        increment_url_cache_hit(video_url)
        
        # Complete in Redis — include credits_cost and updated_balance
        import json as _json
        update_task(
            task_id=task_id,
            status="completed",
            transcript=clean_transcript,
            duration_seconds=cached_data.get("duration_seconds", 0),
            groq_tokens=cached_data.get("groq_tokens", 0),
            completed_at=datetime.now(timezone.utc).timestamp(),
            source_name=source_name or cached_data.get("source_name", "")
        )
        # Store credits info in Redis hash so frontend can read it
        try:
            from app.services.redis_service import get_redis_client as _get_redis
            _rc = _get_redis()
            _rc.hset(f"task:{task_id}", mapping={
                "credits_cost": str(cost),
                "updated_balance": _json.dumps(updated_balance),
            })
        except Exception:
            pass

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
    except Exception as e:
        logger.error(f"Error in simulated processing delay for {task_id}: {e}")

from fastapi import UploadFile

def _get_priority_for_user(user_id: Optional[str]) -> int:
    """
    Return Celery task priority based on subscription tier (2026-07-16):
    Pro=9, Creator=6, Starter=3, active trial=3, Free=1.
    Spacing is deliberate — room to add tiers without renumbering; Free stays
    at 1 so a burst of free traffic can never starve a paid tier.
    Fails safe to 1 — never blocks a job.
    """
    if not user_id:
        return 1
    try:
        from app.services.user_service import get_user_profile
        from app.services.tiers import tier_row, has_active_trial, TRIAL_PRIORITY
        profile = get_user_profile(user_id)
        tier = (profile.get('subscription_tier', 'free') if profile else 'free')
        priority = tier_row(tier)["priority"]
        if priority == 1 and profile and has_active_trial(profile):
            priority = TRIAL_PRIORITY  # trial rides at Starter priority
        return priority
    except Exception:
        return 1

def transcribe_file(
    upload_file: UploadFile,
    source_name: Optional[str] = None,
    client_ip: str = "Unknown",
    user_id: Optional[str] = None,
    via_api: bool = False,
) -> Dict[str, Any]:
    """Transcribe an uploaded audio or video file via streaming to avoid memory bloat.

    Args:
        upload_file: UploadFile object
        source_name: Optional custom name for the output folder
        client_ip: Client IP address
        user_id: User ID from authentication
        via_api: Whether request came via public API key

    Returns:
        Dictionary with task_id and status
    """
    # Validate file size via seek
    try:
        upload_file.file.seek(0, 2)
        file_size = upload_file.file.tell()
        upload_file.file.seek(0)
    except Exception:
        file_size = 0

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

    # Tag API-originated tasks
    if via_api:
        try:
            from app.services.redis_service import get_redis_client
            redis_client = get_redis_client()
            redis_client.hset(f"task:{task_id}", "source", "api")
        except Exception:
            pass

    # Save uploaded file temporarily using streaming
    import shutil
    original_filename = os.path.basename(upload_file.filename or "upload")
    temp_file_path = settings.UPLOAD_DIR / f"{task_id}_{original_filename}"

    try:
        with open(temp_file_path, 'wb') as f:
            shutil.copyfileobj(upload_file.file, f)

        # Submit to Celery queue
        from app.worker.tasks import process_file_task
        process_file_task.apply_async(
            args=[task_id, str(temp_file_path), source_name, client_ip, user_id],
            priority=_get_priority_for_user(user_id),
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
    background_tasks: BackgroundTasks,
    source_name: Optional[str] = None,
    client_ip: str = "Unknown",
    user_id: Optional[str] = None,
    via_api: bool = False,
) -> Dict[str, Any]:
    """Transcribe audio from a video URL.

    Args:
        video_url: URL of the video to transcribe
        source_name: Optional custom name for the output folder
        client_ip: Client IP address
        user_id: User ID from authentication
        via_api: Whether request came via public API key

    Returns:
        Dictionary with task_id and status
    """
    # Reject if queue is full
    if is_queue_full():
        raise ServiceUnavailableError("Server is busy. Please try again in a few minutes.")

    # Extract Video ID to standardize cache hitting
    canonical_id = extract_video_id(video_url)

    # We intentionally skip DB deduplication here so that each user gets
    # their own row in the transcriptions table (for their history).
    # The url_cache check below handles the actual caching.

    # Check Redis for in-progress transcription of same URL
    try:
        from app.services.redis_service import get_redis_client, get_task
        redis_client = get_redis_client()
        processing_key = f"url_processing:{canonical_id}"
        existing_task_id = redis_client.get(processing_key)
        if existing_task_id:
            existing_task_id = existing_task_id.decode('utf-8') if isinstance(existing_task_id, bytes) else existing_task_id
            # Only dedup if the existing task is genuinely still running
            existing_task = get_task(existing_task_id)
            existing_status = existing_task.get("status", "") if existing_task else ""
            if existing_status in ("pending", "processing"):
                logger.info(f"REDIS DEDUP HIT: {canonical_id} actively processing as task {existing_task_id}")
                # The caller is handed another user's task_id; grant them a
                # watcher entry so the /status IDOR guard lets them poll it.
                from app.services.status_auth import grant_watcher
                grant_watcher(existing_task_id, user_id)
                return {
                    "task_id": existing_task_id,
                    "status": "processing",
                    "transcript": None,
                    "summary": None,
                    "output_folder": None,
                }
            else:
                # Stale lock — task already completed/failed. Clear it so we proceed.
                logger.info(f"REDIS DEDUP STALE: {canonical_id} task {existing_task_id} is '{existing_status}', clearing lock")
                redis_client.delete(processing_key)
    except Exception as e:
        logger.warning(f"Redis dedup check failed: {e}")

    # Generate unique task ID
    task_id = str(uuid.uuid4())
    create_task_in_redis(task_id, source_name, user_id)

    # Tag API-originated tasks
    if via_api:
        try:
            redis_client.hset(f"task:{task_id}", "source", "api")
        except Exception:
            pass

    # Set Redis processing lock before submitting to Celery or processing cache
    try:
        redis_client.setex(f"url_processing:{canonical_id}", 7200, task_id)  # 2hr TTL
    except Exception as e:
        logger.warning(f"Failed to set Redis processing lock: {e}")

    # Check URL cache first
    from app.services.supabase_storage_service import check_url_cache, save_transcription, increment_url_cache_hit
    from app.services.redis_service import update_task
    from datetime import datetime

    cached_data = check_url_cache(canonical_id)
    if cached_data:
        logger.info(f"CACHE HIT in API for {canonical_id} (from {video_url}). Bypassing Celery and simulating delay.")
        background_tasks.add_task(simulate_processing_delay, task_id, canonical_id, cached_data, user_id, source_name)
    else:
        # Submit to Celery queue if no cache
        logger.info(f"SUBMIT URL TASK: task_id={task_id}, canonical_id={canonical_id}, video_url={video_url}, source_name={source_name}")
        from app.worker.tasks import process_url_task
        process_url_task.apply_async(
            args=[task_id, video_url, canonical_id, source_name, client_ip, user_id],
            priority=_get_priority_for_user(user_id),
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
        from app.services.transcript_stitcher import segments_to_plain_text
        plain_transcript = segments_to_plain_text(transcript)

        if action == ProcessAction.SUMMARISE:
            result_text, _, _ = ollama_processor.summarise(plain_transcript)
        elif action == ProcessAction.CLEAN:
            result_text, _, _ = ollama_processor.clean_transcript(plain_transcript)
        elif action == ProcessAction.ACTION_ITEMS:
            result_text, _, _ = ollama_processor.extract_action_items(plain_transcript)
        elif action == ProcessAction.TRANSLATE:
            if not language:
                raise ValidationError("Language parameter is required for translate action")
            result_text, _, _ = ollama_processor.translate(plain_transcript, language)
        elif action == ProcessAction.QNA:
            if not question:
                raise ValidationError("Question parameter is required for ask action")
            result_text, _, _ = ollama_processor.ask(plain_transcript, question)
        elif action == ProcessAction.IDENTIFY_SPEAKERS:
            result_text, _, _ = ollama_processor.identify_speakers(plain_transcript)
        else:
            raise ValidationError(f"Unknown action: {action}")

        return result_text

    except Exception as e:
        logger.error(f"Ollama processing error: {e}")
        raise ProcessingError(f"Failed to process transcript: {str(e)}")
