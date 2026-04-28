"""User service for profile-related operations."""
import os
import time
import redis
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Tuple

from app.services.supabase_client import get_supabase_client
from app.services.redis_service import get_redis_client
from app.services.exceptions import ValidationError, NotFoundError, ServiceUnavailableError, ProcessingError, StorageError


def get_user_profile(user_id: str) -> Dict[str, Any]:
    """Get user profile from Supabase."""
    client = get_supabase_client()
    try:
        result = client.from_("profiles").select("*").eq("id", user_id).execute()
        if result.data:
            return result.data[0]
    except Exception as e:
        import sys; sys.stderr.write(f"get_user_profile exception for {user_id}: {e}\n"); sys.stderr.flush()

    import sys; sys.stderr.write(f"Profile not found for user_id={user_id}\n"); sys.stderr.flush()
    raise NotFoundError(f"Profile not found for user_id={user_id}")


def get_available_credits(user_id: str) -> float:
    """Returns the total number of credits a user currently has available."""
    from datetime import datetime, timezone
    profile = get_user_profile(user_id)
    
    tier = profile.get("tier", "free")
    free_credits = float(profile.get("free_credits", 0.0))
    basic_credits = float(profile.get("basic_credits", 0.0))
    pro_credits = float(profile.get("pro_credits", 0.0))
    last_reset_str = profile.get("last_reset_date")

    now_utc = datetime.now(timezone.utc)

    # Simulate free credit reset if necessary just for the count
    if tier == "free":
        needs_reset = False
        if not last_reset_str:
            needs_reset = True
        else:
            try:
                last_reset_date = datetime.fromisoformat(last_reset_str)
                if last_reset_date.date() < now_utc.date():
                    needs_reset = True
            except ValueError:
                pass

        if needs_reset:
            free_credits = float(profile.get("max_free_credits", 5.0))

    return free_credits + basic_credits + pro_credits


def consume_transcription_credit(user_id: str, amount: int = 1) -> Dict[str, Any]:
    """Consumes [amount] credits using automatic cascade: free_credits -> basic_credits -> pro_credits.
    Resets free_credits daily at 12 AM UTC for all users.
    Raises ValueError if all pools are empty.
    Returns the updated profile dict.
    """
    from datetime import datetime, timezone
    import time

    # ---- Step 1: Fetch profile BEFORE acquiring the lock ----
    # get_user_profile has its own retry loop (up to 15 s); keeping this outside
    # the lock means a slow Supabase trigger never blocks other concurrent requests.
    profile = get_user_profile(user_id)

    # ---- Step 2: Acquire per-user Redis lock (guards credit deduction only) ----
    redis_client = None
    lock_key = f"lock:user_credits:{user_id}"
    try:
        redis_client = get_redis_client()
        lock_acquired = False
        for _ in range(50):  # 50 * 0.1 s = 5 s max
            if redis_client.set(lock_key, "1", nx=True, ex=10):
                lock_acquired = True
                break
            time.sleep(0.1)

        if not lock_acquired:
            raise ServiceUnavailableError("Could not acquire lock to consume credit. System busy.")
    except Exception as e:
        if isinstance(e, ServiceUnavailableError):
            raise
        redis_client = None  # Proceed without lock on Redis failure

    # ---- Step 3: Deduct credit (protected by lock) ----
    try:
        # Re-fetch inside lock to get the freshest credit values
        profile = get_user_profile(user_id)

        tier = profile.get("subscription_tier", "free")
        free_credits = profile.get("free_credits", 5.0)
        basic_credits = profile.get("basic_credits", 0.0)
        pro_credits = profile.get("pro_credits", 0.0)
        last_reset = profile.get("last_reset_date")

        now_utc = datetime.now(timezone.utc)

        update_data: Dict[str, Any] = {}

        # Daily reset logic for free_credits (all users get free resets)
        needs_reset = True
        if last_reset:
            try:
                if isinstance(last_reset, str):
                    if last_reset.endswith("Z"):
                        last_reset = last_reset[:-1] + "+00:00"
                    last_reset_dt = datetime.fromisoformat(last_reset)
                else:
                    last_reset_dt = last_reset

                last_reset_utc = last_reset_dt.astimezone(timezone.utc)

                if last_reset_utc.date() == now_utc.date():
                    needs_reset = False
            except Exception as e:
                print(f"Time parse error: {e}")
                pass

        if needs_reset:
            free_credits = 5.0
            update_data["free_credits"] = free_credits
            update_data["last_reset_date"] = now_utc.isoformat()

        # Cascade: try free first, then basic, then pro
        remaining_to_deduct = float(amount)
        
        while remaining_to_deduct > 0:
            if free_credits >= 1.0:
                deduct = min(free_credits, remaining_to_deduct)
                free_credits -= deduct
                remaining_to_deduct -= deduct
                update_data["free_credits"] = free_credits
            elif basic_credits >= 1.0:
                deduct = min(basic_credits, remaining_to_deduct)
                basic_credits -= deduct
                remaining_to_deduct -= deduct
                update_data["basic_credits"] = basic_credits
            elif pro_credits >= 1.0:
                deduct = min(pro_credits, remaining_to_deduct)
                pro_credits -= deduct
                remaining_to_deduct -= deduct
                update_data["pro_credits"] = pro_credits
            else:
                raise ValueError(f"Insufficient credits for transcription. Needed {amount}, but ran out. Please purchase more credits or wait for tomorrow's free reset.")

        return update_user_profile(user_id, update_data)
    finally:
        if redis_client:
            try:
                redis_client.delete(lock_key)
            except Exception:
                pass


def update_user_profile(user_id: str, update_data: Dict[str, Any]) -> Dict[str, Any]:
    """Update user profile in Supabase."""
    client = get_supabase_client()
    result = client.from_("profiles").update(update_data).eq("id", user_id).execute()

    if not result.data:
        raise NotFoundError("Profile not found")

    return result.data[0]


def upload_user_avatar(user_id: str, content: bytes, content_type: str, filename: str) -> str:
    """Upload user avatar to Supabase Storage."""
    ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
    AVATAR_BUCKET = "avatars"

    # Validate MIME type
    if content_type not in ALLOWED_MIME_TYPES:
        raise ValidationError(f"File type not allowed. Accepted: {', '.join(t.replace('image/', '') for t in ALLOWED_MIME_TYPES)}")

    # Validate size
    size_mb = len(content) / (1024 * 1024)
    MAX_AVATAR_SIZE_MB = 2
    if size_mb > MAX_AVATAR_SIZE_MB:
        raise ValidationError(f"File too large. Maximum size is {MAX_AVATAR_SIZE_MB}MB.")

    # Determine file extension
    ext = filename.split(".")[-1].lower() if filename else "jpg"
    if ext not in ("jpg", "jpeg", "png", "webp"):
        ext = "jpg"

    storage_path = f"{user_id}/avatar.{ext}"

    import logging
    import httpx
    from app.config import settings
    logger = logging.getLogger(__name__)
    logger.info(f"[AvatarUpload] user={user_id}, path={storage_path}, content_type={content_type}, size={len(content)} bytes")

    # Upload via direct REST API (bypasses supabase-py RLS issues)
    supabase_url = settings.SUPABASE_URL
    service_key = settings.SUPABASE_SERVICE_ROLE_KEY

    try:
        upload_url = f"{supabase_url}/storage/v1/object/avatars/{storage_path}"
        response = httpx.post(
            upload_url,
            content=content,
            headers={
                "Authorization": f"Bearer {service_key}",
                "apikey": service_key,
                "Content-Type": content_type,
                "x-upsert": "true",
            },
            timeout=30,
        )
        if response.status_code not in (200, 201):
            raise StorageError(f"Storage returned {response.status_code}: {response.text}")
        logger.info(f"[AvatarUpload] Upload succeeded for {storage_path}")
    except StorageError:
        raise
    except Exception as e:
        logger.error(f"[AvatarUpload] Upload FAILED: {type(e).__name__}: {e}")
        raise StorageError(f"Upload failed: {e}")

    # Build public URL
    public_url = f"{supabase_url}/storage/v1/object/public/avatars/{storage_path}"

    # Add cache-busting query param to force browser refresh
    avatar_url = f"{public_url}?t={int(time.time())}"

    # Update profile record
    try:
        client.from_("profiles").update({"avatar_url": avatar_url}).eq("id", user_id).execute()
    except Exception:
        pass  # Non-fatal: URL still returned

    return avatar_url


def change_user_password(user_id: str, email: str, current_password: str, new_password: str) -> None:
    """Change user password via Supabase Auth."""
    if len(new_password) < 6:
        raise ValidationError("New password must be at least 6 characters")

    if new_password != new_password.strip():
        raise ValidationError("Password cannot start or end with whitespace")

    client = get_supabase_client()

    # Verify current password by attempting to sign in
    try:
        verify = client.auth.sign_in_with_password(
            {"email": email, "password": current_password}
        )
        if verify.user is None:
            raise ValidationError("Current password is incorrect")
    except Exception:
        raise ValidationError("Current password is incorrect")

    # Update password via Supabase admin
    try:
        client.auth.admin.update_user(user_id, {"password": new_password})
    except Exception as e:
        raise ProcessingError(f"Password update failed: {e}")


def get_user_stats(user_id: str) -> Dict[str, Any]:
    """Get usage statistics for the current user."""
    try:
        client = get_redis_client()
    except Exception as e:
        raise ServiceUnavailableError(f"Redis unavailable: {e}")

    now_ts = time.time()
    day_start = _start_of_day(now_ts)
    month_start = _start_of_month(now_ts)

    groq_today = 0
    groq_month = 0
    dur_today = 0.0
    dur_month = 0.0
    total_completed = 0

    # Use SCAN (avoid KEYS which blocks Redis) to iterate task:* hashes
    for key_bytes in client.scan_iter(match="task:*", count=200):
        key = key_bytes.decode() if isinstance(key_bytes, bytes) else key_bytes
        # Skip generated/analysis sub-keys — only top-level task hashes
        if ":generated:" in key or ":analysis" in key:
            continue

        raw = client.hgetall(key)
        if not raw:
            continue

        fields = {}
        for k, v in raw.items():
            k_str = k.decode() if isinstance(k, bytes) else k
            v_str = v.decode() if isinstance(v, bytes) else v
            fields[k_str] = v_str

        # Check if this task belongs to the requesting user
        task_user_id = fields.get("user_id")
        if task_user_id and task_user_id != user_id:
            continue

        status = fields.get("status", "")
        if status != "completed":
            continue

        total_completed += 1

        completed_at_str = fields.get("completed_at", "")
        if completed_at_str:
            try:
                completed_at = float(completed_at_str)
            except ValueError:
                completed_at = 0.0
        else:
            completed_at = 0.0

        # groq_tokens
        gt_str = fields.get("groq_tokens", "")
        if gt_str:
            try:
                gt = int(gt_str)
            except ValueError:
                gt = 0
        else:
            gt = 0

        # duration_seconds
        dur_str = fields.get("duration_seconds", "")
        if dur_str:
            try:
                dur = float(dur_str)
            except ValueError:
                dur = 0.0
        else:
            dur = 0.0

        if completed_at >= day_start:
            groq_today += gt
            dur_today += dur
        if completed_at >= month_start:
            groq_month += gt
            dur_month += dur

    # Storage: walk /app/outputs directory
    storage_bytes = _total_output_size(Path("/app/outputs"))

    return {
        "groq_tokens_today": groq_today,
        "groq_tokens_month": groq_month,
        "audio_seconds_today": round(dur_today, 2),
        "audio_seconds_month": round(dur_month, 2),
        "total_transcriptions": total_completed,
        "storage_bytes": storage_bytes,
    }


def get_user_transcriptions(user_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Get the last N completed transcriptions sorted by completed_at desc."""
    try:
        client = get_redis_client()
    except Exception as e:
        raise ServiceUnavailableError(f"Redis unavailable: {e}")

    tasks = []
    for key_bytes in client.scan_iter(match="task:*", count=200):
        key = key_bytes.decode() if isinstance(key_bytes, bytes) else key_bytes
        if ":generated:" in key or ":analysis" in key:
            continue

        raw = client.hgetall(key)
        if not raw:
            continue

        fields = {}
        for k, v in raw.items():
            k_str = k.decode() if isinstance(k, bytes) else k
            v_str = v.decode() if isinstance(v, bytes) else v
            fields[k_str] = v_str

        # Check if this task belongs to the requesting user
        task_user_id = fields.get("user_id")
        if task_user_id and task_user_id != user_id:
            continue

        if fields.get("status") != "completed":
            continue

        task_id = key.replace("task:", "")
        completed_at_str = fields.get("completed_at", "")
        completed_at = float(completed_at_str) if completed_at_str else None

        duration_str = fields.get("duration_seconds", "")
        duration_seconds = float(duration_str) if duration_str else None

        groq_str = fields.get("groq_tokens", "")
        groq_tokens = int(groq_str) if groq_str else None

        tasks.append({
            "task_id": task_id,
            "source_name": fields.get("source_name"),
            "duration_seconds": duration_seconds,
            "groq_tokens": groq_tokens,
            "status": fields.get("status", "completed"),
            "completed_at": completed_at,
            "output_folder": fields.get("output_folder"),
        })

    # Sort by completed_at descending, take last N
    tasks.sort(key=lambda t: t["completed_at"] or 0, reverse=True)
    return tasks[:limit]


def _start_of_day(ts: float) -> float:
    """Return unix timestamp for start of today (UTC)."""
    dt = datetime.fromtimestamp(ts, tz=timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return dt.timestamp()


def _start_of_month(ts: float) -> float:
    """Return unix timestamp for start of current calendar month (UTC)."""
    dt = datetime.fromtimestamp(ts, tz=timezone.utc).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    return dt.timestamp()


def _total_output_size(output_dir: Path) -> int:
    """Recursively sum bytes of all files under output_dir."""
    total = 0
    if not output_dir.exists():
        return 0
    for item in output_dir.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def reset_all_free_credits() -> int:
    """Reset free_credits to 5.0 for all users whose last_reset_date is before today (UTC).

    Called by the daily scheduler at 12 AM UTC. Returns the number of users reset.
    """
    from datetime import timedelta
    import logging

    logger = logging.getLogger(__name__)
    client = get_supabase_client()

    now_utc = datetime.now(timezone.utc)
    today_start_utc = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)

    try:
        # Reset users whose last_reset_date is before today OR is null
        # Supabase doesn't support complex OR in update, so do two passes

        # Pass 1: free users with last_reset_date before today
        result1 = client.from_("profiles").update({
            "free_credits": 5.0,
            "last_reset_date": now_utc.isoformat(),
        }).eq("subscription_tier", "free").lt("last_reset_date", today_start_utc.isoformat()).execute()

        count1 = len(result1.data) if result1.data else 0

        # Pass 2: free users with null last_reset_date
        result2 = client.from_("profiles").update({
            "free_credits": 5.0,
            "last_reset_date": now_utc.isoformat(),
        }).eq("subscription_tier", "free").is_("last_reset_date", "null").execute()

        count2 = len(result2.data) if result2.data else 0

        total = count1 + count2
        logger.info(f"[DailyReset] Reset free_credits for {total} users ({count1} stale + {count2} null)")
        return total

    except Exception as e:
        logger.error(f"[DailyReset] Failed to reset free credits: {e}")
        return 0