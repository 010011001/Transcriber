"""Live transcription WebSocket route and REST preflight endpoint."""
import asyncio
import json
import logging
from typing import Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException
from starlette.websockets import WebSocketState

from app.middleware.auth import require_auth, decode_token
from app.services import live_transcription_service as live_svc
from app.services.exceptions import ProcessingError

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/live/preflight")
async def live_preflight(user: dict = Depends(require_auth)):
    """Pre-flight check: can the user start a live session?"""
    user_id = user.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    
    result = live_svc.preflight_check(user_id)
    return result


@router.websocket("/ws/live")
async def live_transcription_ws(websocket: WebSocket):
    """WebSocket endpoint for live transcription.
    
    Protocol:
    1. Client connects with ?token=JWT
    2. Client sends {type: "start"} after audio permissions granted
    3. Client sends binary audio chunks (WebM/Opus, every 3s)
    4. Server responds with transcript segments and credit events
    5. Client sends {type: "stop"} or disconnects
    """
    # ── Auth via query param ──
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4001, reason="Missing auth token")
        return
    
    try:
        payload = decode_token(token)
    except Exception as e:
        logger.warning(f"[LiveWS] Invalid token: {e}")
        await websocket.close(code=4001, reason="Invalid auth token")
        return
    
    user_id = payload.get("sub")
    if not user_id:
        await websocket.close(code=4001, reason="Invalid token payload")
        return
    
    await websocket.accept()
    
    session_id: Optional[str] = None
    
    try:
        # ── Wait for start message ──
        start_msg = await asyncio.wait_for(websocket.receive_text(), timeout=30)
        start_data = json.loads(start_msg)
        
        if start_data.get("type") != "start":
            await _send_error(websocket, "Expected {type: 'start'} message")
            await websocket.close(code=4002, reason="Protocol error")
            return
        
        # ── Create session (validates credits, pre-deducts) ──
        try:
            session_info = live_svc.create_session(user_id)
            session_id = session_info["session_id"]
        except ValueError as e:
            await _send_error(websocket, str(e))
            await websocket.close(code=4003, reason="Cannot start session")
            return
        
        # ── Send ready ──
        await websocket.send_json({
            "type": "ready",
            "session_id": session_id,
            "credit_type": session_info["credit_type"],
            "minutes_per_credit": session_info["minutes_per_credit"],
            "credits_remaining": session_info["credits_remaining"],
            "credits_consumed": session_info["credits_consumed"],
        })
        
        logger.info(f"[LiveWS] Session {session_id} started for user {user_id}")
        
        # ── Main loop: receive audio chunks ──
        while True:
            try:
                message = await asyncio.wait_for(
                    websocket.receive(),
                    timeout=15,  # Expect data every ~3s, 15s is generous
                )
            except asyncio.TimeoutError:
                # No data received in 15s — likely disconnected
                logger.info(f"[LiveWS] Session {session_id}: timeout waiting for data")
                break
            
            # Check for text messages (stop command)
            if "text" in message:
                try:
                    text_data = json.loads(message["text"])
                    if text_data.get("type") == "stop":
                        logger.info(f"[LiveWS] Session {session_id}: stop requested")
                        break
                except (json.JSONDecodeError, TypeError):
                    pass
                continue
            
            # Binary data = audio chunk
            if "bytes" in message and message["bytes"]:
                audio_bytes = message["bytes"]
                
                if len(audio_bytes) < 100:
                    # Too small to be useful audio
                    continue
                
                # Process in a thread pool to avoid blocking the event loop
                try:
                    result = await asyncio.get_event_loop().run_in_executor(
                        None,
                        live_svc.process_chunk,
                        session_id,
                        audio_bytes,
                    )
                    
                    # Send transcript result
                    if result.get("text"):
                        await websocket.send_json({
                            "type": "transcript",
                            "text": result["text"],
                            "segments": result["segments"],
                            "elapsed_seconds": result["elapsed_seconds"],
                        })
                    elif result.get("silent"):
                        # Chunk was silent — send interim so user knows
                        # we're receiving audio but not detecting speech
                        await websocket.send_json({
                            "type": "interim",
                            "text": "Listening...",
                        })
                    
                    # Check credit timer
                    credit_event = await asyncio.get_event_loop().run_in_executor(
                        None,
                        live_svc.check_credit_timer,
                        session_id,
                        user_id,
                    )
                    
                    if credit_event:
                        await websocket.send_json(credit_event)
                        
                        if credit_event["type"] == "credit_depleted":
                            # No credits left — auto-stop
                            logger.info(f"[LiveWS] Session {session_id}: credits depleted, auto-stopping")
                            break
                    
                except ProcessingError as e:
                    error_msg = str(e)
                    if "Maximum session duration" in error_msg:
                        await _send_error(websocket, "Maximum session duration reached (2 hours)")
                        break
                    else:
                        # Log but continue — one bad chunk shouldn't kill the session
                        logger.warning(f"[LiveWS] Chunk processing error: {e}")
                        await websocket.send_json({
                            "type": "interim",
                            "text": "Processing briefly delayed...",
                        })
                except Exception as e:
                    logger.error(f"[LiveWS] Unexpected chunk error: {e}")
                    await websocket.send_json({
                        "type": "interim",
                        "text": "Processing briefly delayed...",
                    })
        
        # ── Finalize session ──
        if session_id:
            try:
                await websocket.send_json({
                    "type": "interim",
                    "text": "Saving transcript...",
                })
                
                result = await asyncio.get_event_loop().run_in_executor(
                    None,
                    live_svc.finalize_session,
                    session_id,
                )
                
                await websocket.send_json({
                    "type": "complete",
                    "task_id": result["task_id"],
                    "duration_seconds": result["duration_seconds"],
                    "credits_used": result["credits_used"],
                    "segment_count": result["segment_count"],
                })
                
                # Create notification
                try:
                    from app.services.notification_service import create_notification
                    duration_min = round(result["duration_seconds"] / 60, 1)
                    create_notification(
                        user_id=user_id,
                        type="transcription",
                        title="Live transcription saved",
                        message=f"Your live session ({duration_min} min) has been saved.",
                        link=f"/transcript/{result['task_id']}",
                    )
                except Exception as e:
                    logger.warning(f"[LiveWS] Failed to create notification: {e}")

                # Deliver webhook if configured
                try:
                    from app.services.webhook_service import deliver_webhook
                    from app.services.supabase_client import get_supabase_client
                    _client = get_supabase_client()
                    _tr = _client.table("transcriptions").select(
                        "transcript"
                    ).eq("task_id", result["task_id"]).limit(1).execute()
                    _transcript_text = _tr.data[0]["transcript"] if _tr.data else ""
                    deliver_webhook(
                        user_id=user_id,
                        event="live.saved",
                        payload={
                            "task_id": result["task_id"],
                            "transcript": _transcript_text,
                            "duration_seconds": result["duration_seconds"],
                            "segment_count": result["segment_count"],
                        },
                    )
                except Exception as e:
                    logger.warning(f"[LiveWS] Webhook delivery failed: {e}")
                
                session_id = None  # Mark as handled
                
            except Exception as e:
                logger.error(f"[LiveWS] Finalize error: {e}")
                await _send_error(websocket, "Failed to save transcript. Please try again.")
    
    except WebSocketDisconnect:
        logger.info(f"[LiveWS] Client disconnected. Session: {session_id}")
    
    except Exception as e:
        logger.error(f"[LiveWS] Unexpected error: {e}")
        try:
            if websocket.client_state == WebSocketState.CONNECTED:
                await _send_error(websocket, "An unexpected error occurred")
        except Exception:
            pass
    
    finally:
        # If session wasn't finalized (disconnect/error), finalize it
        if session_id:
            try:
                session = live_svc.get_session(session_id)
                if session and session.get("status") == "recording":
                    started_at = float(session.get("started_at", 0))
                    elapsed = asyncio.get_event_loop().time() - started_at if started_at else 0
                    
                    # If less than 10 seconds elapsed, abort and refund
                    import time
                    real_elapsed = time.time() - started_at if started_at else 0
                    if real_elapsed < 10:
                        live_svc.abort_session(session_id)
                        logger.info(f"[LiveWS] Session {session_id} aborted (< 10s)")
                    else:
                        # Finalize and save whatever we have
                        live_svc.finalize_session(session_id)
                        logger.info(f"[LiveWS] Session {session_id} auto-finalized on disconnect")
            except Exception as e:
                logger.error(f"[LiveWS] Cleanup error for session {session_id}: {e}")
        
        try:
            if websocket.client_state == WebSocketState.CONNECTED:
                await websocket.close()
        except Exception:
            pass


async def _send_error(websocket: WebSocket, message: str):
    """Send an error message over WebSocket."""
    try:
        if websocket.client_state == WebSocketState.CONNECTED:
            await websocket.send_json({
                "type": "error",
                "message": message,
            })
    except Exception:
        pass
