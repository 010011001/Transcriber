"""Live transcription WebSocket route and REST preflight endpoint."""
import asyncio
import json
import logging
from typing import Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException
from starlette.websockets import WebSocketState

from app.middleware.auth import require_auth, decode_token
from app.services import live_transcription_service as live_svc
from app.services import coach_service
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
    """WebSocket endpoint for live transcription via AssemblyAI real-time API.

    Protocol:
    1. Client connects with ?token=JWT
    2. Client sends {type: "start"}
    3. Client streams raw PCM16 mono 16kHz binary audio
    4. Server forwards audio to AssemblyAI, returns partial/final transcripts
    5. Client sends {type: "stop"} or disconnects

    NOTE: Speaker diarization is intentionally NOT performed for live
    transcription — the UI shows a flat timestamped list. The client receives
    a list of timestamped sentence segments only.
    """
    # ── Auth ──────────────────────────────────────────────────────────────────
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

    session_id = None
    aai_session = None
    aai_key_label = None  # set once a pooled AssemblyAI key is acquired; released in finally
    segments = []        # accumulated final segments
    elapsed_seconds = 0.0
    # AI coach state — set from the start message, read in on_final.
    # None/empty means the coach is disabled for this session.
    coach_mode: str = "off"
    coach_profile_id: Optional[str] = None

    try:
        # ── Wait for start ────────────────────────────────────────────────────
        start_msg = await asyncio.wait_for(websocket.receive_text(), timeout=30)
        start_data = json.loads(start_msg)

        if start_data.get("type") != "start":
            await _send_error(websocket, "Expected {type: 'start'} message")
            await websocket.close(code=4002, reason="Protocol error")
            return

        # ── Parse optional coach configuration from start message ──────────
        # The client (web app or extension) passes coach_mode and
        # coach_profile_id. If absent or invalid, coach is disabled.
        raw_mode = (start_data.get("coach_mode") or "off")
        if raw_mode in ("interview", "sales", "discovery"):
            coach_mode = raw_mode
        else:
            coach_mode = "off"
        raw_pid = start_data.get("coach_profile_id")
        if isinstance(raw_pid, str) and raw_pid.strip():
            coach_profile_id = raw_pid.strip()
        else:
            coach_profile_id = None

        # ── Create billing session ────────────────────────────────────────────
        try:
            session_info = live_svc.create_session(
                user_id, coach_mode=coach_mode, coach_profile_id=coach_profile_id
            )
            session_id = session_info["session_id"]
        except ValueError as e:
            await _send_error(websocket, str(e))
            await websocket.close(code=4003, reason="Cannot start session")
            return

        # ── Connect to AssemblyAI ─────────────────────────────────────────────
        from app.services.assemblyai_service import AssemblyAIRealtimeSession
        from app.services.assemblyai_key_pool import get_assemblyai_key_pool

        # Reserve the least-loaded AssemblyAI key for this session. Released
        # once in the finally block below (covers every exit path).
        aai_pool = get_assemblyai_key_pool()
        try:
            aai_key, aai_key_label = aai_pool.acquire_key()
        except RuntimeError as e:
            await _send_error(websocket, "Live transcription is busy right now. Please try again in a few minutes.")
            await websocket.close(code=4003, reason="No AssemblyAI capacity")
            if session_id:
                live_svc.abort_session(session_id)
                session_id = None
            logger.warning(f"[LiveWS] No AssemblyAI key available: {e}")
            return

        import time
        session_start = time.time()
        last_partial_text = None  # Track the most recent interim text

        def on_partial(text: str):
            nonlocal last_partial_text
            last_partial_text = text
            asyncio.create_task(websocket.send_json({
                "type": "partial",
                "text": text,
            }))

        def on_final(text: str, audio_start: float, audio_end: float = 0.0):
            nonlocal last_partial_text
            last_partial_text = None  # Partial was committed as final
            # Use wall-clock elapsed time for display timestamps
            now = time.time()
            elapsed = round(now - session_start, 2)
            # audio_start from AssemblyAI is ms from stream start — convert to seconds
            start_sec = round(audio_start, 2) if audio_start > 0 else round(elapsed, 2)
            end_sec = round(audio_end, 2) if audio_end > start_sec else round(start_sec + max(1.0, len(text.split()) * 0.35), 2)

            # The turn text is now punctuated (format_turns=true), so split it
            # into one row per sentence. A turn that holds several sentences then
            # renders as several lines instead of one run-on block — this is the
            # readability the user asked for ("put it on the next line"). The
            # splitter also drops hallucinated fragments. Falls back to the whole
            # turn when there's only one sentence (or no punctuation).
            turn_seg = {"start": start_sec, "end": end_sec, "text": text}
            sentence_segs = live_svc.expand_segments_to_sentences([turn_seg]) or [turn_seg]

            new_segments = []
            for s in sentence_segs:
                seg = {
                    "start": s.get("start", start_sec),
                    "end": s.get("end", end_sec),
                    "text": s.get("text", text),
                    "elapsed": elapsed,
                }
                segments.append(seg)
                new_segments.append(seg)

            asyncio.create_task(websocket.send_json({
                "type": "transcript",
                "text": text,
                "segments": new_segments,
                "elapsed_seconds": elapsed,
            }))

            # ── AI coach fire-and-forget ────────────────────────────────
            # Runs in a background task. Never blocks the transcript send
            # above — `asyncio.create_task` schedules it on the event loop
            # and returns immediately. The coach service itself swallows
            # all errors, so this can never break the session.
            # Uses a rolling 3-segment buffer for cross-sentence context.
            if coach_mode in ("interview", "sales", "discovery"):
                recent = [s["text"] for s in segments[-3:]]
                sid = session_id or ""
                asyncio.create_task(coach_service.maybe_send_coach_suggestion(
                    websocket=websocket,
                    session_id=sid,
                    recent_segments=recent,
                    mode=coach_mode,
                    profile_id=coach_profile_id,
                ))

        def on_aai_error(msg: str):
            # Cool this key off if AssemblyAI rejects it (auth/limit), so a bad
            # or maxed-out key drops out of rotation for other sessions.
            lowered = (msg or "").lower()
            if any(t in lowered for t in ("401", "403", "unauthorized", "forbidden", "limit", "exceed")):
                aai_pool.report_auth_failure(aai_key_label)
            asyncio.create_task(_send_error(websocket, msg))

        aai_session = AssemblyAIRealtimeSession(
            on_partial=on_partial,
            on_final=on_final,
            on_error=on_aai_error,
            api_key=aai_key,
        )

        connected = await aai_session.connect()
        if not connected:
            # Connect failed — cool this key off and free its slot before bailing.
            aai_pool.report_auth_failure(aai_key_label)
            await _send_error(websocket, "Could not connect to transcription service. Please try again.")
            await websocket.close(code=4003, reason="AssemblyAI connection failed")
            if session_id:
                live_svc.abort_session(session_id)
                session_id = None
            return

        # ── Send ready ────────────────────────────────────────────────────────
        await websocket.send_json({
            "type": "ready",
            "session_id": session_id,
            "credit_type": session_info["credit_type"],
            "minutes_per_credit": session_info["minutes_per_credit"],
            "credits_remaining": session_info["credits_remaining"],
            "credits_consumed": session_info["credits_consumed"],
        })

        logger.info(f"[LiveWS] AssemblyAI session {session_id} started for user {user_id}")



        # ── Main loop: receive PCM audio from client ───────────────────────────
        last_ttl_refresh = 0.0  # tracks last Redis TTL heartbeat (epoch seconds)
        while True:
            try:
                message = await asyncio.wait_for(
                    websocket.receive(),
                    timeout=15,
                )
            except asyncio.TimeoutError:
                logger.info(f"[LiveWS] Session {session_id}: timeout")
                break

            # Text control messages
            if "text" in message:
                try:
                    text_data = json.loads(message["text"])
                    if text_data.get("type") == "stop":
                        logger.info(f"[LiveWS] Session {session_id}: stop requested")
                        break
                except (json.JSONDecodeError, TypeError):
                    pass
                continue

            # Binary = raw PCM16 audio — forward directly to AssemblyAI
            if "bytes" in message and message["bytes"]:
                audio_bytes = message["bytes"]
                if len(audio_bytes) < 32:
                    continue
                await aai_session.send_audio(audio_bytes)

                # Rolling Redis heartbeat — refresh session TTL every 60 s so
                # the key stays alive for sessions of any length.  Uses
                # run_in_executor to avoid blocking the event loop.
                now_ts = time.time()
                if now_ts - last_ttl_refresh >= 60:
                    await asyncio.get_event_loop().run_in_executor(
                        None, live_svc.refresh_session_ttl, session_id
                    )
                    last_ttl_refresh = now_ts

                # Update elapsed
                elapsed_seconds = time.time() - session_start

                # Credit timer check
                try:
                    credit_event = await asyncio.get_event_loop().run_in_executor(
                        None,
                        live_svc.check_credit_timer,
                        session_id,
                        user_id,
                    )
                    if credit_event:
                        await websocket.send_json(credit_event)
                        if credit_event["type"] == "credit_depleted":
                            logger.info(f"[LiveWS] Session {session_id}: credits depleted")
                            break
                except Exception as e:
                    logger.warning(f"[LiveWS] Credit check error: {e}")

        # ── Terminate AssemblyAI session (flush final transcripts) ────────────
        if aai_session:
            await aai_session.terminate()
            await asyncio.sleep(0.5)  # Brief wait for any last finals
            aai_session = None

        # ── Commit any remaining partial text that wasn't finalized ───────────
        # AssemblyAI may not flush the last partial as a final before terminate.
        # If there's still uncommitted partial text, append it as a segment so
        # the user doesn't lose their last spoken words.
        if last_partial_text and last_partial_text.strip():
            elapsed = round(time.time() - session_start, 2)
            seg = {
                "start": elapsed,
                "end": round(elapsed + max(1.0, len(last_partial_text.split()) * 0.35), 2),
                "text": last_partial_text.strip(),
                "elapsed": elapsed,
            }
            segments.append(seg)
            logger.info(f"[LiveWS] Session {session_id}: committed remaining partial text ({len(last_partial_text)} chars)")

        # ── Finalize billing session ──────────────────────────────────────────
        # IMPORTANT: finalize_session() MUST run before any websocket.send_json()
        # calls. If the client is already dead (OS-killed PWA), send_json raises
        # and aborts the entire block — leaving the session lock in Redis forever.
        if session_id:
            try:
                # Store segments into Redis before finalizing
                import json as _json
                from app.services.redis_service import get_redis_client
                redis_client = get_redis_client()
                segments_key = f"live:segments:{session_id}"
                for seg in segments:
                    redis_client.rpush(segments_key, _json.dumps(seg))

                # Notify client we're saving — best-effort, ignore failures
                try:
                    await websocket.send_json({"type": "interim", "text": "Saving transcript..."})
                except Exception:
                    pass

                result = await asyncio.get_event_loop().run_in_executor(
                    None,
                    live_svc.finalize_session,
                    session_id,
                )
                session_id = None  # Lock released — clear immediately

                # Best-effort: inform client and send notification
                try:
                    await websocket.send_json({
                        "type": "complete",
                        "task_id": result["task_id"],
                        "duration_seconds": result["duration_seconds"],
                        "credits_used": result["credits_used"],
                        "segment_count": result["segment_count"],
                    })
                except Exception:
                    pass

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
                    logger.warning(f"[LiveWS] Notification error: {e}")

            except Exception as e:
                logger.error(f"[LiveWS] Finalize error: {e}")
                try:
                    await _send_error(websocket, "Failed to save transcript. Please try again.")
                except Exception:
                    pass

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
        # Clean up AssemblyAI connection
        if aai_session:
            try:
                await aai_session.terminate()
            except Exception:
                pass

        # Release the pooled AssemblyAI key slot (idempotent floor-at-0).
        # Runs on every exit path; safe even if connect failed.
        if aai_key_label:
            try:
                aai_pool.release_key(aai_key_label)
            except Exception:
                pass

        # Finalize billing session if not already done
        if session_id:
            try:
                import time as _time
                import json as _json
                from app.services.redis_service import get_redis_client

                session = live_svc.get_session(session_id)
                if session and session.get("status") in ("recording", "stopping"):
                    started_at = float(session.get("started_at", 0))
                    real_elapsed = _time.time() - started_at if started_at else 0

                    if real_elapsed < 10:
                        live_svc.abort_session(session_id)
                        logger.info(f"[LiveWS] Session {session_id} aborted (< 10s)")
                    else:
                        # Push any collected segments before finalize
                        redis_client = get_redis_client()
                        segments_key = f"live:segments:{session_id}"
                        for seg in segments:
                            redis_client.rpush(segments_key, _json.dumps(seg))
                        live_svc.finalize_session(session_id)
                        logger.info(f"[LiveWS] Session {session_id} auto-finalized")
            except Exception as e:
                logger.error(f"[LiveWS] Cleanup error: {e}")
                # FIX: Force-clear the session lock even if finalize raised.
                # Without this, a Supabase/Redis error during finalize leaves
                # status=recording in Redis and the user is locked out.
                try:
                    _redis = get_redis_client()
                    _redis.delete(f"live:session:{session_id}")
                    _redis.delete(f"live:segments:{session_id}")
                    count = _redis.decr("live:active_count")
                    if count and int(count) < 0:
                        _redis.set("live:active_count", "0")
                    logger.warning(f"[LiveWS] Session {session_id}: force-cleared lock after cleanup error")
                except Exception as force_err:
                    logger.error(f"[LiveWS] Session {session_id}: force-clear also failed: {force_err}")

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
