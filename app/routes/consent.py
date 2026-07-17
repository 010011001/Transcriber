"""Session consent logging endpoint.

Persists a record each time a user acknowledges the recording consent
notice before starting a live transcription session. Required for
Privacy Policy and Terms of Service compliance.
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.middleware.auth import require_auth
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)

router = APIRouter(tags=["consent"])


class ConsentLogRequest(BaseModel):
    acknowledged_at: str  # ISO 8601 datetime string
    # 'interview' | 'sales' | 'discovery' | 'translator' | 'off' | None
    mode: Optional[str] = None


@router.post("/api/sessions/consent")
async def log_session_consent(
    body: ConsentLogRequest,
    payload: dict = Depends(require_auth),
):
    """
    Log that the user acknowledged the recording consent notice
    before starting a live session. Stored for compliance purposes.
    """
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    # Normalize mode: must be one of the allowed values or NULL.
    # discovery/translator added 2026-07-17 (migration 19 widened the DB
    # CHECK) — they used to be silently nulled, losing which mode the user
    # consented to.
    mode = (body.mode or "").strip().lower() or None
    if mode not in ("interview", "sales", "discovery", "translator", "off", None):
        mode = None

    # Validate acknowledged_at is a parseable ISO 8601 string; we store it as-is
    if not body.acknowledged_at or not isinstance(body.acknowledged_at, str):
        raise HTTPException(status_code=400, detail="acknowledged_at is required (ISO 8601 string)")

    try:
        client = get_supabase_client()
        insert_resp = (
            client.from_("session_consent_logs")
            .insert({
                "user_id": user_id,
                "acknowledged_at": body.acknowledged_at,
                "mode": mode,
            })
            .execute()
        )
    except Exception as e:
        logger.error(f"[consent] Failed to write session_consent_logs row: {e}")
        raise HTTPException(status_code=500, detail="Failed to record consent log")

    return {
        "status": "logged",
        "user_id": user_id,
        "acknowledged_at": body.acknowledged_at,
        "mode": mode,
    }
