"""Text chat with your own assistant — the Chat tab on Voice/Chat AI.

Normal dashboard surface: cookie auth + browser-origin guard, and the same
Pro gate the Voice tab uses. It is the same product, reached by typing instead
of speaking, so it must not be easier to get at than the spoken version.
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.middleware.auth import require_auth
from app.services import inapp_chat_service as chat
from app.services.inapp_chat_service import ChatError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/voice-chat", tags=["voice-chat"])


def _fail(e: ChatError) -> HTTPException:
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
            "message": "Chat Assistant is available on the Pro plan or during your free trial.",
            "upgrade_url": "/pricing",
        })
    return profile


class StartRequest(BaseModel):
    profile_id: Optional[str] = None


@router.post("/sessions")
async def start_chat(body: StartRequest, user=Depends(require_auth)):
    """Open a chat. Nothing is charged until the assistant actually replies."""
    _gate(user["sub"])
    try:
        return await chat.start_session(user["sub"], body.profile_id)
    except ChatError as e:
        raise _fail(e)


class TurnRequest(BaseModel):
    message: str = Field(..., min_length=1)


@router.post("/sessions/{session_id}/turn")
async def chat_turn(session_id: str, body: TurnRequest, user=Depends(require_auth)):
    profile = _gate(user["sub"])
    try:
        return await chat.run_turn(user["sub"], session_id, body.message,owner_profile=profile)
    except ChatError as e:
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
