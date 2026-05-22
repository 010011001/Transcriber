"""Statistics service for calculating dashboard and usage statistics."""
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional
import redis

from app.config import settings
from app.services.redis_service import get_redis_client

logger = logging.getLogger(__name__)


def get_dashboard_stats(user_id: Optional[str] = None) -> Dict[str, Any]:
    """Get current active tasks and last transcription stats.

    Returns:
        Dictionary with last_transcription and active_tasks information
    """
    last_task = None
    last_duration = None
    last_groq_tokens = None
    last_ollama_tokens = None
    total_transcripts = 0
    total_minutes_transcribed = 0

    try:
        redis_client = get_redis_client()
        active_tasks_info = []

        # Scan for all task keys (exclude Celery result keys with @ in them)
        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key

            # Skip Celery internal keys (they have @ in the key name)
            if "@" in key_str:
                continue

            task_id = key_str.replace("task:", "")

            # Get task data as hash — skip keys that are not hashes
            task = {}
            try:
                raw_data = redis_client.hgetall(key)
                if raw_data:
                    for k, v in raw_data.items():
                        k_str = k.decode('utf-8') if isinstance(k, bytes) else k
                        v_str = v.decode('utf-8') if isinstance(v, bytes) else v
                        task[k_str] = None if v_str == "" or v_str == "None" else v_str
            except redis.ResponseError:
                # Key is not a hash (e.g., Celery result string key) — skip
                continue

            if user_id and task.get("user_id") != user_id:
                continue

            status_val = task.get("status")

            # Find most recent completed task
            if status_val == "completed":
                completed_at = task.get("completed_at")
                if completed_at:
                    if not last_task or completed_at > last_task.get("completed_at", ""):
                        last_task = task
                        last_duration = task.get("duration_seconds")
                        last_groq_tokens = task.get("groq_tokens")
                        last_ollama_tokens = task.get("ollama_tokens")

            # Find active tasks (only include tasks younger than 10 minutes)
            if status_val in ("pending", "processing"):
                if task.get("source") == "api":
                    continue
                created_at = task.get("created_at")
                age_seconds = 0
                has_created_at = False
                if created_at:
                    try:
                        age_seconds = time.time() - float(created_at)
                        has_created_at = True
                    except (ValueError, TypeError):
                        pass
                # Skip tasks older than 10 minutes OR with missing created_at (stale/orphaned)
                if not has_created_at or age_seconds > 600:
                    continue
                filename = str(task.get("source_name") or "Audio Upload")
                active_tasks_info.append({
                    "id": task_id,
                    "filename": filename,
                    "status": status_val,
                    "worker": task.get("worker"),
                    "created_at": created_at,
                    "age_seconds": age_seconds
                })

    except Exception as e:
        logger.error(f"Failed to get dashboard stats from Redis: {e}")
        active_tasks_info = []

    if user_id:
        try:
            from app.services.supabase_client import get_supabase_client
            supabase = get_supabase_client()
            # Fetch completed transcriptions for this user to calculate totals
            response = supabase.table('transcriptions').select('duration_seconds').eq('user_id', user_id).in_('status', ['completed']).execute()
            if response.data:
                total_transcripts = len(response.data)
                total_seconds = sum((float(t.get('duration_seconds') or 0)) for t in response.data)
                total_minutes_transcribed = int(total_seconds / 60)
        except Exception as e:
            logger.error(f"Failed to get total transcripts stats from Supabase: {e}")

    return {
        "last_transcription": {
            "source_name": last_task.get("source_name") if last_task else None,
            "worker": last_task.get("worker") if last_task else None,
            "status": "completed",
            "duration_seconds": last_duration,
            "groq_tokens": last_groq_tokens,
            "ollama_tokens": last_ollama_tokens,
        } if last_task else None,
        "active_tasks": active_tasks_info,
        "total_transcripts": total_transcripts,
        "total_minutes_transcribed": total_minutes_transcribed
    }


def get_queue_status() -> Dict[str, int]:
    """Get queue status by counting tasks in each status category.

    Returns:
        Dictionary with counts for pending, processing, completed, failed tasks
    """
    counts = {"pending": 0, "processing": 0, "completed": 0, "failed": 0}

    try:
        redis_client = get_redis_client()
        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key
            if "@" in key_str:
                continue
            status = redis_client.hget(key, "status")
            if status:
                s = status.decode('utf-8') if isinstance(status, bytes) else status
                if s in counts:
                    counts[s] += 1
    except Exception as e:
        logger.error(f"Failed to get queue status: {e}")

    return counts


def get_recent_transcriptions(user_id: str, limit: int = 10, skip: int = 0) -> Dict[str, List[Dict[str, Any]]]:
    """Get the most recent completed transcription tasks.

    Args:
        user_id: The authenticated user's ID
        limit: Maximum number of tasks to return
        skip: Number of tasks to skip for pagination

    Returns:
        Dictionary with tasks list
    """
    try:
        from app.services.supabase_client import get_supabase_client
        supabase = get_supabase_client()

        # Query Supabase for transcriptions
        response = supabase.table('transcriptions') \
            .select('id, task_id, title, source_type, source_name, duration_seconds, status, created_at, completed_at, groq_tokens, transcript, credits_cost, created_via') \
            .eq('user_id', user_id) \
            .in_('status', ['completed', 'failed']) \
            .order('created_at', desc=True) \
            .range(skip, skip + limit - 1) \
            .execute()

        tasks = []
        for row in response.data:
            # Map Supabase result payload to match frontend expected format
            task_data = {
                "id": row.get('id'),
                "task_id": row.get('task_id') or row.get('id'),
                "status": row.get('status'),
                "source_name": row.get('source_name') or "Audio Upload",
                "source_type": row.get('source_type'),
                "duration_seconds": row.get('duration_seconds'),
                "created_at": row.get('created_at'),
                "completed_at": row.get('completed_at'),
                "time": row.get('created_at'),
                "transcript": row.get('transcript'),
                "title": row.get('title'),
                "groq_tokens": row.get('groq_tokens') or 0,
                "credits_cost": row.get('credits_cost'),
                "created_via": row.get('created_via'),
            }
            # Calculate duration string for frontend mapping backward compatibility
            duration_str = "--"
            if task_data["duration_seconds"]:
                try:
                    secs = float(task_data["duration_seconds"])
                    m = int(secs // 60)
                    s = int(secs % 60)
                    duration_str = f"{m}m {s}s" if m > 0 else f"{s}s"
                except (ValueError, TypeError):
                    pass
            task_data["duration"] = duration_str

            tasks.append(task_data)

        return {"tasks": tasks}

    except Exception as e:
        logger.error(f"Failed to fetch recent transcriptions from Supabase: {e}")
        return {"tasks": []}


def get_error_rate() -> Dict[str, Dict[str, Any]]:
    """Calculate error rate from today and last 7 days.

    Returns:
        Dictionary with today and last_7_days error rate statistics
    """
    utc_now = datetime.now(timezone.utc)

    # UTC today start (midnight UTC)
    today_start = utc_now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_ts = today_start.timestamp()
    week_start_ts = (utc_now - timedelta(days=7)).timestamp()

    today_total = 0
    today_failed = 0
    week_total = 0
    week_failed = 0

    try:
        redis_client = get_redis_client()
        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key
            if "@" in key_str:
                continue

            status = redis_client.hget(key, "status")
            completed_at = redis_client.hget(key, "completed_at")
            if not status:
                continue

            s = status.decode('utf-8') if isinstance(status, bytes) else status
            completed_ts = None
            if completed_at:
                try:
                    completed_ts = float(completed_at.decode('utf-8') if isinstance(completed_at, bytes) else completed_at)
                except (ValueError, TypeError):
                    pass

            # Week stats
            if completed_ts and completed_ts >= week_start_ts:
                week_total += 1
                if s == "failed":
                    week_failed += 1

            # Today stats
            if completed_ts and completed_ts >= today_start_ts:
                today_total += 1
                if s == "failed":
                    today_failed += 1

    except Exception as e:
        logger.error(f"Failed to get error rate: {e}")

    def calc_rate(total, failed):
        if total == 0:
            return 0.0
        return round((total - failed) / total * 100, 1)

    return {
        "today": {"total": today_total, "failed": today_failed, "success_rate": calc_rate(today_total, today_failed)},
        "last_7_days": {"total": week_total, "failed": week_failed, "success_rate": calc_rate(week_total, week_failed)},
    }


def get_usage_stats() -> Dict[str, Dict[str, Any]]:
    """Calculate and return daily (UTC) and weekly usage statistics from Redis.

    Returns:
        Dictionary with daily and weekly usage statistics
    """
    utc_now = datetime.now(timezone.utc)
    today_start = utc_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    week_start = (utc_now - timedelta(days=7)).timestamp()

    daily = {"duration_seconds": 0.0, "groq_tokens": 0, "ollama_tokens": 0}
    week = {"duration_seconds": 0.0, "groq_tokens": 0, "ollama_tokens": 0}

    try:
        redis_client = get_redis_client()
        for key in redis_client.scan_iter("task:*"):
            key_str = key.decode("utf-8") if isinstance(key, bytes) else key
            if "@" in key_str:
                continue

            data = redis_client.hgetall(key)
            status = data.get(b"status", b"").decode() if isinstance(data.get(b"status"), bytes) else data.get("status", "")
            if status != "completed":
                continue
            completed_at = data.get(b"completed_at", b"").decode() if isinstance(data.get(b"completed_at"), bytes) else data.get("completed_at", "")
            if not completed_at:
                continue
            try:
                ts = float(completed_at)
                duration = float(data.get(b"duration_seconds", b"0") or 0)
                groq = int(data.get(b"groq_tokens", b"0") or 0)
                ollama = int(data.get(b"ollama_tokens", b"0") or 0)

                if ts >= week_start:
                    week["duration_seconds"] += duration
                    week["groq_tokens"] += groq
                    week["ollama_tokens"] += ollama

                if ts >= today_start:
                    daily["duration_seconds"] += duration
                    daily["groq_tokens"] += groq
                    daily["ollama_tokens"] += ollama
            except (ValueError, TypeError):
                continue
    except Exception as e:
        logger.error(f"Failed to get usage stats from Redis: {e}")

    return {"daily": daily, "week": week}