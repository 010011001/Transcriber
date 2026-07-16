"""Profile routes: avatar upload, profile update, password change, stats."""
import time
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from pydantic import BaseModel

from app.middleware.auth import require_auth
from app.services.user_service import (
    get_user_profile,
    update_user_profile,
    upload_user_avatar,
    change_user_password,
    get_user_stats,
    get_user_transcriptions
)

router = APIRouter(tags=["profile"])


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = None
    birthdate: str | None = None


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
    credits_cost: float | None = 1.0
    created_via: str | None = "webapp"


class ProfileTranscriptionsResponse(BaseModel):
    transcriptions: list[TranscriptionSummary]


class ProfileResponse(BaseModel):
    id: str
    email: str | None = None
    full_name: str | None = None
    birthdate: str | None = None
    avatar_url: str | None = None
    subscription_tier: str | None = None
    free_credits: float | None = None
    # 2026-07-16 pool model (basic/pro pools retired):
    sub_credits: float | None = None
    addon_credits: float | None = None
    trial_credits: float | None = None
    sub_status: str | None = None
    sub_renews_at: str | None = None
    coach_previews_used: int | None = None
    last_reset_date: str | None = None
    trial_ends_at: str | None = None  # only the free trial has an expiry
    ai_cards_used_today: int | None = None
    ai_cards_reset_date: str | None = None
    terms_accepted_at: str | None = None
    # {service_name: bool} — see app.services.access_control
    access_summary: dict | None = None


@router.get("/me", response_model=ProfileResponse)
async def get_profile(payload: dict = Depends(require_auth)):
    """Get the current user's full profile."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    try:
        profile_data = get_user_profile(user_id)
        # Attach access_summary so /profile/me matches /auth/me shape.
        try:
            from app.services.access_control import user_access_summary
            profile_data["access_summary"] = user_access_summary(profile_data)
        except Exception:
            profile_data["access_summary"] = None
        return ProfileResponse(**profile_data)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/stats", response_model=ProfileStatsResponse)
async def get_profile_stats(payload: dict = Depends(require_auth)):
    """Get usage statistics for the current user."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    try:
        stats = get_user_stats(user_id)
        return ProfileStatsResponse(**stats)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Service unavailable: {e}")


@router.get("/transcriptions", response_model=ProfileTranscriptionsResponse)
async def get_profile_transcriptions(payload: dict = Depends(require_auth)):
    """Get the last 10 completed transcriptions sorted by completed_at desc."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    try:
        transcriptions = get_user_transcriptions(user_id, limit=10)
        return ProfileTranscriptionsResponse(transcriptions=[TranscriptionSummary(**t) for t in transcriptions])
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Service unavailable: {e}")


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

    if not update_data:
        raise HTTPException(status_code=400, detail="No fields to update")

    try:
        updated_profile = update_user_profile(user_id, update_data)
        return ProfileResponse(**updated_profile)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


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

    # Read file content
    content = await file.read()

    try:
        avatar_url = upload_user_avatar(user_id, content, file.content_type, file.filename)
        return AvatarResponse(avatar_url=avatar_url)
    except (ValueError, Exception) as e:
        err_msg = str(e)
        # Map validation errors to 400
        if "File type not allowed" in err_msg or "too large" in err_msg:
            raise HTTPException(status_code=400, detail=err_msg)
        raise HTTPException(status_code=500, detail=err_msg)


@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    body: PasswordChangeRequest,
    payload: dict = Depends(require_auth),
):
    """Change the current user's password."""
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    email = payload.get("email", "")

    try:
        change_user_password(user_id, email, body.current_password, body.new_password)
        return MessageResponse(message="Password updated successfully")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
