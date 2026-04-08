"""Profile routes: avatar upload, profile update, password change, stats."""
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import redis
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from pydantic import BaseModel

from app.middleware.auth import require_auth
from app.services.supabase_client import get_supabase_client

router = APIRouter(tags=["profile"])

ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_AVATAR_SIZE_MB = 2
AVATAR_BUCKET = "avatars"


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = None
    birthdate: str | None = None
    gender: str | None = None


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str


class AvatarResponse(BaseModel):
    avatar_url: str


class MessageResponse(BaseModel):
    message: str


class ProfileStatsResponse(BaseModel):
    groq_tokens_today: int = 0
    groq_tokens_month: int = 0
    audio_seconds_today: float = 0.0
    audio_seconds_month: float = 0.0
    total_transcriptions: int = 0
    storage_bytes: int = 0
    daily_limit_seconds: int = 7200
    monthly_limit_seconds: int = 28800


class TranscriptionSummary(BaseModel):
    task_id: str
    source_name: str | None
    duration_seconds: float | None
    groq_tokens: int | None
    status: str
    completed_at: float | None
    output_folder: str | None


class ProfileTranscriptionsResponse(BaseModel):
    transcriptions: list[TranscriptionSummary]


class ProfileResponse(BaseModel):
    id: str
    email: str | None = None
    full_name: str | None = None
    birthdate: str | None = None
    gender: str | None = None
    avatar_url: str | None = None


def _user_to_dict(user):
    if user is None:
        return None
    if hasattr(user, "model_dump"):
        return user.model_dump()
    return vars(user)


@router.get("/me", response_model=ProfileResponse)
async def get_profile(payload: dict = Depends(require_auth)):
    """Get the current user's full profile."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    client = get_supabase_client()
    result = client.from_("profiles").select("*").eq("id", user_id).maybe_single().execute()

    if result.data is None:
        raise HTTPException(status_code=404, detail="Profile not found")

    return ProfileResponse(**result.data)


@router.get("/stats", response_model=ProfileStatsResponse)
async def get_profile_stats(payload: dict = Depends(require_auth)):
    """Get usage statistics for the current user."""
    redis_url = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    try:
        client = redis.from_url(redis_url)
    except Exception:
        raise HTTPException(status_code=503, detail="Redis unavailable")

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

    return ProfileStatsResponse(
        groq_tokens_today=groq_today,
        groq_tokens_month=groq_month,
        audio_seconds_today=round(dur_today, 2),
        audio_seconds_month=round(dur_month, 2),
        total_transcriptions=total_completed,
        storage_bytes=storage_bytes,
    )


@router.get("/transcriptions", response_model=ProfileTranscriptionsResponse)
async def get_profile_transcriptions(payload: dict = Depends(require_auth)):
    """Get the last 10 completed transcriptions sorted by completed_at desc."""
    redis_url = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    try:
        client = redis.from_url(redis_url)
    except Exception:
        raise HTTPException(status_code=503, detail="Redis unavailable")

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

        if fields.get("status") != "completed":
            continue

        task_id = key.replace("task:", "")
        completed_at_str = fields.get("completed_at", "")
        completed_at = float(completed_at_str) if completed_at_str else None

        duration_str = fields.get("duration_seconds", "")
        duration_seconds = float(duration_str) if duration_str else None

        groq_str = fields.get("groq_tokens", "")
        groq_tokens = int(groq_str) if groq_str else None

        tasks.append(
            TranscriptionSummary(
                task_id=task_id,
                source_name=fields.get("source_name"),
                duration_seconds=duration_seconds,
                groq_tokens=groq_tokens,
                status=fields.get("status", "completed"),
                completed_at=completed_at,
                output_folder=fields.get("output_folder"),
            )
        )

    # Sort by completed_at descending, take last 10
    tasks.sort(key=lambda t: t.completed_at or 0, reverse=True)
    return ProfileTranscriptionsResponse(transcriptions=tasks[:10])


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


@router.put("/update", response_model=ProfileResponse)
async def update_profile(
    body: ProfileUpdateRequest,
    payload: dict = Depends(require_auth),
):
    """Update the current user's profile fields."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    update_data = {}
    if body.full_name is not None:
        update_data["full_name"] = body.full_name.strip()
    if body.birthdate is not None:
        update_data["birthdate"] = body.birthdate
    if body.gender is not None:
        update_data["gender"] = body.gender

    if not update_data:
        raise HTTPException(status_code=400, detail="No fields to update")

    client = get_supabase_client()
    result = (
        client.from_("profiles")
        .update(update_data)
        .eq("id", user_id)
        .execute()
    )

    if not result.data:
        raise HTTPException(status_code=404, detail="Profile not found")

    return ProfileResponse(**result.data[0])


@router.post("/avatar", response_model=AvatarResponse)
async def upload_avatar(
    file: UploadFile = File(...),
    payload: dict = Depends(require_auth),
):
    """Upload a profile avatar image.

    Accepts JPEG, PNG, or WebP images up to 2MB.
    Stored in Supabase Storage under 'avatars/{user_id}/avatar.{ext}'.
    """
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    # Validate MIME type
    if file.content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"File type not allowed. Accepted: {', '.join(t.replace('image/', '') for t in ALLOWED_MIME_TYPES)}",
        )

    # Read and validate size
    content = await file.read()
    size_mb = len(content) / (1024 * 1024)
    if size_mb > MAX_AVATAR_SIZE_MB:
        raise HTTPException(
            status_code=400,
            detail=f"File too large. Maximum size is {MAX_AVATAR_SIZE_MB}MB.",
        )

    # Determine file extension
    ext = file.filename.split(".")[-1].lower() if file.filename else "jpg"
    if ext not in ("jpg", "jpeg", "png", "webp"):
        ext = "jpg"

    storage_path = f"{user_id}/avatar.{ext}"

    client = get_supabase_client()

    # Upload to Supabase Storage
    try:
        client.storage.from_(AVATAR_BUCKET).upload(
            storage_path,
            content,
            {"content-type": file.content_type},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Upload failed: {e}")

    # Get public URL
    public_url = client.storage.from_(AVATAR_BUCKET).get_public_url(storage_path)

    # Add cache-busting query param to force refresh
    avatar_url = f"{public_url}?t={int(time.time())}"

    # Update profile record
    try:
        client.from_("profiles").update({"avatar_url": avatar_url}).eq("id", user_id).execute()
    except Exception:
        pass  # Non-fatal: URL still returned

    return AvatarResponse(avatar_url=avatar_url)


@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    body: PasswordChangeRequest,
    payload: dict = Depends(require_auth),
):
    """Change the current user's password."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    if len(body.new_password) < 6:
        raise HTTPException(status_code=400, detail="New password must be at least 6 characters")

    if body.new_password != body.new_password.strip():
        raise HTTPException(status_code=400, detail="Password cannot start or end with whitespace")

    client = get_supabase_client()

    # Verify current password by attempting to sign in
    try:
        verify = client.auth.sign_in_with_password(
            {"email": payload.get("email", ""), "password": body.current_password}
        )
        if verify.user is None:
            raise HTTPException(status_code=401, detail="Current password is incorrect")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="Current password is incorrect")

    # Update password via Supabase admin
    try:
        client.auth.admin.update_user(user_id, {"password": body.new_password})
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Password update failed: {e}")

    return MessageResponse(message="Password updated successfully")
