"""API key management endpoints."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional

from app.middleware.auth import require_auth
from app.services.api_key_service import (
    generate_api_key,
    get_api_key_info,
    revoke_api_key,
)

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


class ApiKeyResponse(BaseModel):
    key: str          # Raw key — shown ONCE only
    prefix: str
    created_at: Optional[str] = None


class ApiKeyInfoResponse(BaseModel):
    has_key: bool
    prefix: Optional[str] = None
    created_at: Optional[str] = None
    last_used_at: Optional[str] = None


class RevokeResponse(BaseModel):
    revoked: bool


@router.post("/generate", response_model=ApiKeyResponse)
async def generate_key(user=Depends(require_auth)):
    """
    Generate a new API key for the authenticated user.
    Requires Basic or Pro subscription (or active free trial).
    The raw key is returned ONCE — store it immediately.
    Calling this again invalidates the previous key.
    """
    import asyncio
    from functools import partial
    from app.services.user_service import get_user_profile
    from datetime import datetime, timezone

    user_id = user["sub"]

    # Run sync Supabase call in thread pool to avoid blocking the event loop
    loop = asyncio.get_event_loop()
    try:
        profile = await loop.run_in_executor(None, partial(get_user_profile, user_id))
    except Exception as e:
        raise HTTPException(
            status_code=404,
            detail={"error": "profile_not_found", "message": f"Could not load profile: {e}"}
        )

    def _has_tools_access(prof: dict) -> bool:
        """
        Returns True if user has access to Studio AI and API tools.
        Rules:
        - basic/pro with active subscription_ends_at → True
        - basic/pro with expired/null subscription_ends_at → False (downgraded)
        - free with active trial → True
        - free with no/expired trial → False
        """
        tier = prof.get("subscription_tier", "free")

        if tier in ("basic", "pro"):
            subscription_ends_at = prof.get("subscription_ends_at")
            if not subscription_ends_at:
                return True  # No expiry set yet — allow (legacy accounts)
            try:
                ends_dt = datetime.fromisoformat(
                    str(subscription_ends_at).replace("Z", "+00:00")
                )
                return datetime.now(timezone.utc) < ends_dt
            except Exception:
                return True  # Parse error — fail open

        if tier == "free":
            trial_ends_at = prof.get("trial_ends_at")
            if not trial_ends_at:
                return False
            try:
                trial_dt = datetime.fromisoformat(
                    str(trial_ends_at).replace("Z", "+00:00")
                )
                return datetime.now(timezone.utc) < trial_dt
            except Exception:
                return False

        return False

    if not _has_tools_access(profile):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "api_access_denied",
                "message": "API key generation requires Basic or Pro plan."
            }
        )

    result = await loop.run_in_executor(None, partial(generate_api_key, user_id))
    return ApiKeyResponse(key=result["key"], prefix=result["prefix"])


@router.get("/info", response_model=ApiKeyInfoResponse)
async def get_key_info(user=Depends(require_auth)):
    """
    Get current API key info (prefix and metadata only).
    Never returns the raw key.
    """
    import asyncio
    from functools import partial

    loop = asyncio.get_event_loop()
    info = await loop.run_in_executor(None, partial(get_api_key_info, user["sub"]))
    if not info:
        return ApiKeyInfoResponse(has_key=False)

    return ApiKeyInfoResponse(
        has_key=True,
        prefix=info["key_prefix"],
        created_at=str(info["created_at"]),
        last_used_at=str(info["last_used_at"]) if info["last_used_at"] else None,
    )


@router.delete("/revoke", response_model=RevokeResponse)
async def revoke_key(user=Depends(require_auth)):
    """Revoke the current API key immediately."""
    import asyncio
    from functools import partial

    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, partial(revoke_api_key, user["sub"]))
    return RevokeResponse(revoked=True)
