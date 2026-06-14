"""Redis-backed session management for chunked file uploads.

Each upload session tracks which chunks have been received, the path to the
assembled temp file, and metadata needed to hand off to Celery on finalize.

Redis key format: chunk_upload:{session_id}  (hash)
Redis TTL: CHUNK_SESSION_TTL_HOURS (default 24h)

The chunks_received field is a comma-separated list of received chunk indexes
(e.g. "0,1,3"). This is stored as a string for simplicity and Redis
compatibility; we never store more than a few hundred indexes per upload.
"""

import logging
import time
import uuid
from typing import Optional

import redis

from app.config import settings

logger = logging.getLogger(__name__)

SESSION_KEY_PREFIX = "chunk_upload:"


def _get_redis() -> redis.Redis:
    """Return a Redis client from the configured URL."""
    return redis.from_url(settings.REDIS_URL)


def _session_key(session_id: str) -> str:
    return f"{SESSION_KEY_PREFIX}{session_id}"


def create_session(
    user_id: str,
    task_id: str,
    filename: str,
    total_size: int,
    total_chunks: int,
    source_name: Optional[str],
) -> str:
    """Create a new upload session in Redis and return its session_id.

    Args:
        user_id: Authenticated user's ID (stored to validate ownership).
        task_id: Pre-generated Celery task UUID.
        filename: Original filename, used to build the final file path.
        total_size: Total assembled file size in bytes (informational).
        total_chunks: Expected number of chunks.
        source_name: Optional display name for the transcription.

    Returns:
        A new unique session_id string.
    """
    session_id = str(uuid.uuid4())
    temp_file_path = str(settings.UPLOAD_DIR / f"chunk_session_{session_id}.tmp")
    ttl_seconds = settings.CHUNK_SESSION_TTL_HOURS * 3600

    client = _get_redis()
    client.hset(
        _session_key(session_id),
        mapping={
            "session_id": session_id,
            "user_id": user_id,
            "task_id": task_id,
            "filename": filename,
            "total_size": str(total_size),
            "total_chunks": str(total_chunks),
            "source_name": source_name or "",
            "temp_file_path": temp_file_path,
            "chunks_received": "",  # comma-sep list of chunk indexes
            "created_at": str(time.time()),
        },
    )
    client.expire(_session_key(session_id), ttl_seconds)
    logger.info(
        f"[ChunkUpload] Session {session_id} created for user {user_id}, "
        f"task {task_id}, {total_chunks} chunks expected"
    )
    return session_id


def get_session(session_id: str) -> Optional[dict]:
    """Fetch session data from Redis.

    Returns:
        Dict with session fields, or None if session doesn't exist (expired
        or never created).
    """
    try:
        client = _get_redis()
        raw = client.hgetall(_session_key(session_id))
        if not raw:
            return None
        # Decode bytes keys/values from Redis
        return {
            (k.decode() if isinstance(k, bytes) else k): (
                v.decode() if isinstance(v, bytes) else v
            )
            for k, v in raw.items()
        }
    except Exception as e:
        logger.error(f"[ChunkUpload] Failed to fetch session {session_id}: {e}")
        return None


def get_received_indexes(session: dict) -> set[int]:
    """Parse the chunks_received field into a set of received chunk indexes."""
    raw = session.get("chunks_received", "")
    if not raw:
        return set()
    return {int(x) for x in raw.split(",") if x.strip().isdigit()}


def record_chunk_received(session_id: str, chunk_index: int) -> bool:
    """Append chunk_index to the chunks_received list in Redis.

    This is called AFTER a chunk has been successfully written to disk.
    It is safe to call on a chunk that is not yet in the list.

    Returns:
        True on success, False if the session no longer exists.
    """
    try:
        client = _get_redis()
        key = _session_key(session_id)

        # Atomically read current list and append, using a pipeline
        with client.pipeline() as pipe:
            pipe.hget(key, "chunks_received")
            current_raw, = pipe.execute()

        current_raw = current_raw.decode() if isinstance(current_raw, bytes) else (current_raw or "")
        received = {int(x) for x in current_raw.split(",") if x.strip().isdigit()}
        received.add(chunk_index)
        new_value = ",".join(str(x) for x in sorted(received))

        client.hset(key, "chunks_received", new_value)
        return True
    except Exception as e:
        logger.error(f"[ChunkUpload] Failed to record chunk {chunk_index} for session {session_id}: {e}")
        return False


def is_complete(session: dict) -> bool:
    """Return True if all expected chunks have been received."""
    total = int(session.get("total_chunks", 0))
    received = get_received_indexes(session)
    return len(received) >= total and total > 0


def delete_session(session_id: str) -> None:
    """Delete the Redis session key (e.g. after finalize or cancel)."""
    try:
        _get_redis().delete(_session_key(session_id))
        logger.info(f"[ChunkUpload] Session {session_id} deleted from Redis")
    except Exception as e:
        logger.warning(f"[ChunkUpload] Failed to delete session {session_id}: {e}")
