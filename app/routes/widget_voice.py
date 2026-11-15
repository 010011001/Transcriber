"""Spoken conversations in the embeddable widget.

Same loop as /ws/voice-agent — AssemblyAI streaming STT, Ollama reply shaped by
the owner's Voice profile, Orpheus TTS back — but the speaker is an ANONYMOUS
VISITOR on the customer's website rather than the account holder. That changes
three things and nothing else:

  auth      a signed widget visitor token, not a ws_ticket
  billing   the OWNER pays, at the voice rate, with its own daily cap
  storage   nothing is saved unless the owner turned storage on

VoiceTurnController is reused wholesale rather than forked. It already owns the
strict turn-taking, the hard mic lock while the agent speaks, the reply timeout
and the tool-call filler; a second copy would drift within a release.

CAPACITY. Voice shares the AssemblyAI streaming pool with Live Transcript, and
on the free tier the binding limit is NEW SESSIONS PER MINUTE, not concurrent
streams. Widget voice is short, high-churn conversations — the exact shape that
exhausts a start-rate limit. So admission is checked twice (before the socket is
accepted, and again at key acquisition) and every refusal is soft: the visitor
keeps their text chat, which needs none of these resources.
"""
import asyncio
import json
import logging
import time
from typing import Dict, List, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import settings
from app.services import voice_agent_service as va
from app.services import widget_service as ws
from app.routes.voice_agent import (
    VoiceTurnController, _safe_send, _make_stt_callbacks, drain_final_turn,
    run_idle_watchdog,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.websocket("/ws/widget-voice")
async def widget_voice_ws(websocket: WebSocket):
    if not settings.ASSISTANT_VOICE_ENABLED:
        await websocket.accept()
        await websocket.send_json({'type':'error','message':'Voice conversations have been retired. Please use chat.'})
        await websocket.close(code=4004)
        return
    token = websocket.query_params.get("token") or ""
    origin = websocket.headers.get("origin") or ""

    # Validate BEFORE accepting, like /ws/live and /ws/voice-agent: an
    # unauthorised caller should never get as far as a live socket.
    try:
        admitted = ws.start_voice_session(token, origin)
    except ws.WidgetError as e:
        await websocket.close(code=4003, reason=str(e)[:120])
        return
    except Exception as e:
        logger.error(f"[WidgetVoiceWS] admission failed: {e}")
        await websocket.close(code=1011)
        return

    await websocket.accept()

    widget_id = admitted["widget_id"]
    owner_id = admitted["owner_id"]
    config = admitted["config"]

    aai_session = None
    aai_lease = None
    idle_task = None
    voice_session_id = f"widgetvoice-{admitted['visitor_id']}"
    turns: List[Dict] = []
    history: List[Dict[str, str]] = []
    session_start = time.time()

    try:
        # Tier-fair admission against the shared pool.
        if va.get_active_voice_count() >= settings.MAX_VOICE_SESSIONS:
            await _safe_send(websocket, {"type": "voice_unavailable", "reason": "busy"})
            await websocket.close(code=4003)
            return
        va.register_voice_session(voice_session_id)

        persona = await va.get_persona(
            admitted["profile_id"], max_chars=settings.WIDGET_PERSONA_MAX_CHARS
        )

        from app.services.assemblyai_service import AssemblyAIRealtimeSession
        from app.services.assemblyai_key_pool import get_assemblyai_key_pool
        pool = get_assemblyai_key_pool()
        try:
            aai_key, aai_lease = pool.acquire_key()
        except RuntimeError:
            # Soft failure on purpose: the visitor still has text chat, which
            # needs none of this.
            await _safe_send(websocket, {"type": "voice_unavailable", "reason": "busy"})
            await websocket.close(code=4003)
            return

        loop = asyncio.get_event_loop()

        from app.services.voice_tools import ToolContext
        controller = VoiceTurnController(
            websocket,
            history=history,
            turns=turns,
            session_start=session_start,
            persona=persona,
            user_name="",       # a visitor is a stranger — never guess at a name
            tool_context=ToolContext(
                user_id=owner_id,          # tools act as the OWNER, never the visitor
                profile_id=admitted["profile_id"],
                timezone=ws._owner_timezone(config, owner_id),
                channel=va.VOICE_CHANNEL,
                surface="widget",
            ),
        )
        on_partial, on_final = _make_stt_callbacks(controller, websocket, loop)

        def on_aai_error(msg: str):
            lowered = (msg or "").lower()
            if any(t in lowered for t in ("401", "403", "unauthorized", "forbidden", "limit", "exceed")):
                pool.report_auth_failure(aai_lease)
            asyncio.run_coroutine_threadsafe(
                _safe_send(websocket, {"type": "error", "message": msg}), loop
            )

        aai_session = AssemblyAIRealtimeSession(
            on_partial=on_partial, on_final=on_final,
            on_error=on_aai_error, api_key=aai_key,
            # A conversation, not a transcript: wait for the caller to finish.
            conversational=True,
        )
        if not await aai_session.connect():
            await _safe_send(websocket, {"type": "voice_unavailable", "reason": "busy"})
            await websocket.close(code=1011)
            return

        await _safe_send(websocket, {"type": "ready"})
        await controller.announce_state()
        # A visitor who wanders off must not keep billing the owner or hold a
        # streaming slot the rest of the platform could use.
        idle_task = asyncio.create_task(run_idle_watchdog(controller, websocket))

        last_touch = time.time()
        while True:
            message = await websocket.receive()
            now = time.time()
            if now - last_touch > 30:
                va.touch_voice_session(voice_session_id)
                last_touch = now
            if message.get("type") == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                if controller.listening:
                    await aai_session.send_audio(message["bytes"])
            elif message.get("text") is not None:
                try:
                    payload = json.loads(message["text"])
                    if payload.get("type") == "contact_details":
                        # Typed, not spoken: exactly what the visitor meant.
                        await controller.submit_typed_contact(
                            payload.get("email") or "", payload.get("phone") or "")
                        continue
                    if payload.get("type") == "stop":
                        # A visitor who stops the mic mid-sentence must still
                        # get an answer — see drain_final_turn.
                        await drain_final_turn(controller, aai_session)
                        break
                except Exception:
                    continue

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.error(f"[WidgetVoiceWS] session error: {e}")
    finally:
        if idle_task is not None:
            idle_task.cancel()
        if aai_session is not None:
            try:
                await aai_session.terminate()
            except Exception:
                pass
        if aai_lease is not None:
            try:
                from app.services.assemblyai_key_pool import get_assemblyai_key_pool
                get_assemblyai_key_pool().release_key(aai_lease)
            except Exception:
                pass
        va.unregister_voice_session(voice_session_id)

        duration = time.time() - session_start
        try:
            ws.finish_voice_session(widget_id, owner_id, turns, duration)
        except Exception as e:
            logger.error(f"[WidgetVoiceWS] billing failed: {e}")

        # Persist only if the owner opted in — same rule as the text lane.
        try:
            if config.get("store_conversations") and any(t.get("role") == "user" for t in turns):
                import secrets as _secrets
                va.save_voice_ai_transcript(
                    user_id=owner_id,
                    session_id=f"widget-{_secrets.token_hex(8)}",
                    turns=turns,
                    duration_seconds=duration,
                    credits_used=0.0,   # already metered above
                    source_type="widget_chat",
                    title_prefix="Website voice chat",
                )
        except Exception as e:
            logger.error(f"[WidgetVoiceWS] transcript save failed: {e}")
