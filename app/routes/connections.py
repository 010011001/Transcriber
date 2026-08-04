"""Owner-facing connection management.

Normal dashboard surface: cookie auth + browser-origin guard. Secrets go IN
here and never come back out — the list endpoint returns a label and config
only, so a compromised session cannot read a webhook URL or signing secret it
did not already know.
"""
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.middleware.auth import require_auth
from app.services import connection_service as cs

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/connections", tags=["connections"])


def _gate(user_id: str) -> None:
    """Connections exist to serve the assistant, so they follow its tier."""
    from app.services.access_control import can_access, Service
    from app.services.user_service import get_user_profile
    try:
        profile = get_user_profile(user_id)
    except Exception:
        profile = {"subscription_tier": "free"}
    if not can_access(profile, Service.VOICE_AGENT):
        raise HTTPException(status_code=403, detail={
            "code": "not_entitled",
            "message": "Connections are available on the Pro plan or during your free trial.",
            "upgrade_url": "/pricing",
        })


@router.get("")
async def list_my_connections(user=Depends(require_auth)):
    from app.services.secret_box import is_configured
    return {
        "connections": cs.list_connections(user["sub"]),
        # Surfaced so the UI can say "ask the operator to set
        # CONNECTION_SECRET_KEY" instead of failing on save with a 500.
        "encryption_ready": is_configured(),
    }


class WebhookConnectionRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=2000)
    signing_secret: str = Field(default="", max_length=200)
    tools: Optional[List[str]] = None


@router.post("/webhook")
async def save_webhook(body: WebhookConnectionRequest, user=Depends(require_auth)):
    """Point the assistant's booking tools at a workflow you control."""
    _gate(user["sub"])
    try:
        return cs.save_webhook_connection(
            user["sub"], body.url, body.signing_secret, body.tools
        )
    except cs.ConnectionError_ as e:
        raise HTTPException(status_code=e.status_code,
                            detail={"code": e.code, "message": str(e)})
    except Exception as e:
        logger.error(f"[Connections] webhook save failed: {e}")
        raise HTTPException(status_code=500, detail={
            "code": "save_failed",
            "message": "Could not save the connection. Check the server has CONNECTION_SECRET_KEY set.",
        })


class CalcomConnectionRequest(BaseModel):
    api_key: str = Field(..., min_length=8, max_length=500)
    event_type_id: int = Field(..., ge=1)
    slots_api_version: str = Field(default="", max_length=20)
    bookings_api_version: str = Field(default="", max_length=20)
    # What this owner insists on before a booking is taken. "email or phone" is
    # always enforced regardless — a booking with neither can never be found
    # again, so it could never be moved or cancelled.
    require_email: bool = False
    require_phone: bool = False
    require_service: bool = False
    require_notes: bool = False
    # 0 disables it. Clamped to a week server-side.
    change_cutoff_hours: float = Field(default=0, ge=0, le=168)


@router.post("/calcom")
async def save_calcom(body: CalcomConnectionRequest, user=Depends(require_auth)):
    """Connect Cal.com. The key is verified before it is stored."""
    _gate(user["sub"])
    try:
        return cs.save_calcom_connection(
            user["sub"], body.api_key, body.event_type_id,
            body.slots_api_version, body.bookings_api_version,
            booking_rules={
                "require_email": body.require_email,
                "require_phone": body.require_phone,
                "require_service": body.require_service,
                "require_notes": body.require_notes,
                "change_cutoff_hours": body.change_cutoff_hours,
            },
        )
    except cs.ConnectionError_ as e:
        raise HTTPException(status_code=e.status_code,
                            detail={"code": e.code, "message": str(e)})
    except Exception as e:
        logger.error(f"[Connections] calcom save failed: {e}")
        raise HTTPException(status_code=500, detail={
            "code": "save_failed",
            "message": "Could not save the connection. Check the server has CONNECTION_SECRET_KEY set.",
        })


@router.post("/test")
async def test_connection(user=Depends(require_auth)):
    """Fire a real check_availability at whichever backend is connected and show
    what came back — verbatim, including failures.

    Debugging this from inside a live conversation is miserable; this turns
    "the assistant says it can't check" into the actual response.
    """
    _gate(user["sub"])
    from datetime import datetime, timedelta, timezone as _tz
    from app.services.voice_tools.base import ToolContext
    from app.services.voice_tools.providers.booking import _dispatch, _active_provider

    when = (datetime.now(_tz.utc) + timedelta(days=1)).replace(
        hour=14, minute=0, second=0, microsecond=0
    )
    active = _active_provider(user["sub"])
    result = _dispatch(
        "check_availability",
        {
            "startDateTime": when.strftime("%Y-%m-%dT%H:%M:%S+00:00"),
            "durationMinutes": 30,
            "timeZone": "UTC",
            "service": "Connection test",
        },
        ToolContext(user_id=user["sub"], timezone="UTC", channel="chat", surface="app"),
    )
    return {
        "provider": active[0] if active else None,
        "sent": {"tool": "check_availability", "startDateTime": when.isoformat()},
        "received": result,
    }


# Kept so an older cached bundle does not 404 mid-session.
@router.post("/webhook/test")
async def test_webhook_legacy(user=Depends(require_auth)):
    return await test_connection(user)


@router.delete("/{provider}")
async def delete_my_connection(provider: str, user=Depends(require_auth)):
    if provider not in cs.PROVIDERS:
        raise HTTPException(status_code=404, detail={"code": "unknown_provider",
                                                     "message": "Unknown connection."})
    cs.delete_connection(user["sub"], provider)
    return {"deleted": True}
