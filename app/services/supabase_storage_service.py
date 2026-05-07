"""Supabase storage service for transcription data."""
import logging
from typing import Optional, Dict, Any
from datetime import datetime, timezone

from app.services.supabase_client import get_supabase_client
from app.services.transcript_stitcher import segments_to_plain_text

logger = logging.getLogger(__name__)


def get_transcription_by_task_id(task_id: str) -> Optional[Dict[str, Any]]:
    """Get a transcription record by task_id."""
    try:
        client = get_supabase_client()
        result = client.table("transcriptions").select("*").eq(
            "task_id", task_id
        ).limit(1).execute()
        if result.data:
            return result.data[0]
        return None
    except Exception as e:
        logger.error(f"Failed to get transcription by task_id {task_id}: {e}")
        return None


def save_transcription(user_id: str, task_id: str, data: Dict[str, Any]) -> Optional[str]:
    """Save transcription data to Supabase transcriptions table.
    
    Args:
        user_id: The user ID
        task_id: The task ID
        data: Dictionary containing transcription data
        
    Returns:
        transcription_id if successful, None otherwise
    """
    try:
        client = get_supabase_client()
        
        # Prepare transcription data
        transcription_data = {
            "user_id": user_id,
            "task_id": task_id,
            "title": data.get("source_name", "Untitled"),
            "source_type": data.get("source_type", "unknown"),
            "source_url": data.get("source_url", ""),
            "transcript": segments_to_plain_text(data.get("transcript", "")),
            "content_type": data.get("content_type", "audio"),
            "status": "completed",
            "from_cache": data.get("from_cache", False),
            "duration_seconds": data.get("duration_seconds", 0),
            "groq_tokens": data.get("groq_tokens", 0),
            "source_name": data.get("source_name", ""),
            "credits_cost": data.get("credits_cost", 1.0),
            "created_via": data.get("created_via", "webapp"),
            "completed_at": datetime.now(timezone.utc).isoformat()
        }
        
        # Insert into transcriptions table
        response = client.from_("transcriptions").insert(transcription_data).execute()
        
        if response.data:
            transcription_id = response.data[0]["id"]
            logger.info(f"Saved transcription {transcription_id} for user {user_id}")
            return transcription_id
        else:
            logger.error("Failed to save transcription: No data returned")
            return None
            
    except Exception as e:
        logger.error(f"Error saving transcription: {e}")
        return None


def check_url_cache(source_url: str) -> Optional[Dict[str, Any]]:
    """Check if URL exists in cache and return cached data.
    
    Args:
        source_url: The URL to check
        
    Returns:
        Dictionary with cached data or None if not found
    """
    try:
        client = get_supabase_client()
        
        # Query url_cache table
        response = client.from_("url_cache").select("*").eq("source_url", source_url).execute()
        
        if response.data and len(response.data) > 0:
            cached_data = response.data[0]
            logger.info(f"Cache hit for URL: {source_url}")

            # duration_seconds is not in url_cache — look it up from transcriptions
            duration_seconds = 0
            try:
                dur_resp = client.from_("transcriptions").select(
                    "duration_seconds"
                ).ilike("source_url", f"%{source_url}%").neq(
                    "duration_seconds", 0
                ).order(
                    "created_at", desc=True
                ).limit(1).execute()
                if dur_resp.data and dur_resp.data[0].get("duration_seconds"):
                    duration_seconds = dur_resp.data[0]["duration_seconds"]
            except Exception as e:
                logger.warning(f"Failed to fetch duration from transcriptions: {e}")

            return {
                "transcript": cached_data.get("transcript", ""),
                "groq_tokens": cached_data.get("groq_tokens", 0),
                "duration_seconds": duration_seconds,
                "source_name": cached_data.get("source_name", ""),
                "content_type": cached_data.get("content_type", "video")
            }
        else:
            logger.info(f"Cache miss for URL: {source_url}")
            return None
            
    except Exception as e:
        logger.error(f"Error checking URL cache: {e}")
        return None


def save_url_cache(source_url: str, data: Dict[str, Any]) -> bool:
    """Save URL and transcription data to cache.
    
    Args:
        source_url: The video ID to cache (must be <= 20 chars, no http/slashes)
        data: Dictionary containing transcription data
        
    Returns:
        True if successful, False otherwise
    """
    # Pre-validate against DB constraint chk_url_cache_video_id_only
    if len(source_url) > 100 or 'http' in source_url or '/' in source_url:
        logger.error(
            f"URL cache constraint violation BLOCKED — "
            f"source_url='{source_url}' (len={len(source_url)}) "
            f"contains_http={'http' in source_url} contains_slash={'/' in source_url}. "
            f"Expected a bare video ID (<= 100 chars, no http, no slashes)."
        )
        return False

    try:
        client = get_supabase_client()
        
        # Prepare cache data
        cache_data = {
            "source_url": source_url,
            "transcript": segments_to_plain_text(data.get("transcript", "")),
            "groq_tokens": data.get("groq_tokens", 0),
            "source_name": data.get("source_name", ""),
            "content_type": data.get("content_type", "video"),
            "hit_count": 0
        }
        
        # Insert into url_cache table
        response = client.from_("url_cache").insert(cache_data).execute()
        
        if response.data:
            logger.info(f"Saved URL cache entry for video_id: {source_url}")
            return True
        else:
            logger.error(f"Failed to save URL cache for video_id '{source_url}': No data returned")
            return False
            
    except Exception as e:
        logger.error(f"Error saving URL cache for video_id '{source_url}': {e}")
        return False


def increment_url_cache_hit(source_url: str) -> bool:
    """Increment the hit count for a cached URL.
    
    Args:
        source_url: The URL to increment hit count for
        
    Returns:
        True if successful, False otherwise
    """
    try:
        client = get_supabase_client()
        
        # Update hit_count and last_used_at via RPC
        client.rpc(
            "increment_cache_hit", 
            {"cache_url": source_url}
        ).execute()
        
        logger.info(f"Incremented cache hit for URL: {source_url}")
        return True
        
    except Exception as e:
        logger.error(f"Error incrementing URL cache hit: {e}")
        return False
