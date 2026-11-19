"""Private dashboard chat for paid tiers and active trials.

Cookie auth and the browser-origin guard protect the dashboard. Publishing,
business tools and the public Chat API have separate Pro permissions.
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.middleware.auth import require_auth
from app.services import inapp_chat_service as chat
from app.services.inapp_chat_service import ChatError
from app.services.private_chat_usage import ChatUsageError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/voice-chat", tags=["voice-chat"])


def _fail(e) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail={"code": e.code, "message": str(e)})


def _gate(user_id: str) -> dict:
    from app.services.access_control import can_access, Service
    from app.services.user_service import get_user_profile
    try:
        profile = get_user_profile(user_id)
    except Exception:
        profile = {"subscription_tier": "free"}
    if not can_access(profile, Service.CHAT_ASSISTANT):
        raise HTTPException(status_code=403, detail={
            "code": "not_entitled",
            "message": "Private Chat Assistant requires Starter, Creator, Pro or an active free trial.",
            "upgrade_url": "/pricing",
        })
    return profile


class StartRequest(BaseModel):
    profile_id: Optional[str] = None


@router.get('/usage')
async def chat_usage(user=Depends(require_auth)):
    _gate(user['sub'])
    from app.services.private_chat_usage import usage
    from starlette.concurrency import run_in_threadpool
    try:
        return await run_in_threadpool(usage,user['sub'])
    except ChatUsageError as exc:
        raise _fail(exc)


@router.post("/sessions")
async def start_chat(body: StartRequest, user=Depends(require_auth)):
    """Open a chat. Nothing is charged until the assistant actually replies."""
    _gate(user["sub"])
    try:
        return await chat.start_session(user["sub"], body.profile_id)
    except (ChatError,ChatUsageError) as e:
        raise _fail(e)


class TurnRequest(BaseModel):
    message: str = Field(..., min_length=1)


@router.post("/sessions/{session_id}/turn")
async def chat_turn(session_id: str, body: TurnRequest, user=Depends(require_auth)):
    profile = _gate(user["sub"])
    try:
        return await chat.run_turn(user["sub"], session_id, body.message,owner_profile=profile)
    except (ChatError,ChatUsageError) as e:
        raise _fail(e)
    except Exception as e:
        logger.error(f"[InAppChat] turn crashed: {e}")
        raise HTTPException(status_code=500, detail={
            "code": "internal", "message": "Sorry — something went wrong."})


@router.post("/sessions/{session_id}/end")
async def end_chat(session_id: str, user=Depends(require_auth)):
    """Finish and save the conversation to Transcripts.

    Best-effort: a chat left open is swept after the idle window, so failing
    here loses nothing.
    """
    try:
        return chat.end_session(session_id, user["sub"])
    except Exception as e:
        logger.warning(f"[InAppChat] end failed: {e}")
        return {"ended": False}


# Canonical routes; legacy dashboard clients keep their existing URLs.
chat_router = APIRouter(prefix='/api/chat',tags=['chat-assistant'])
for route in router.routes:
    chat_router.add_api_route(route.path.removeprefix('/api/voice-chat'),route.endpoint,methods=list(route.methods))
