"""Live transcription WebSocket route and REST preflight endpoint."""
import asyncio
import json
import logging
from typing import Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException
from starlette.websockets import WebSocketState

from app.middleware.auth import require_auth, enforce_browser_origin
from app.services.ws_ticket_service import redeem_ws_ticket
from app.services import live_transcription_service as live_svc
from app.services import coach_service
from app.services import translator_service
from app.services.exceptions import ProcessingError

logger = logging.getLogger(__name__)

router = APIRouter()


async def _safe_send(websocket: WebSocket, payload: dict) -> None:
    """Fire-and-forget send that LOGS failures instead of swallowing them.

    Segment/partial sends are scheduled with `asyncio.create_task` so the receive
    loop never blocks on a slow client. An un-awaited bare `send_json`, however,
    drops its exception on the floor — a finalized segment can silently fail to
    reach the browser (broken pipe, half-open socket) even though it was already
    persisted to Redis. Wrapping the send makes that failure observable in logs.
    """
    try:
        await websocket.send_json(payload)
    except Exception as e:
        ptype = payload.get("type", "?")
        logger.warning(f"[LiveWS] send '{ptype}' failed: {e}")


@router.get("/api/live/preflight")
async def live_preflight(user: dict = Depends(require_auth)):
    """Pre-flight check: can the user start a live session?"""
    user_id = user.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    result = live_svc.preflight_check(user_id)
    return result


@router.post("/api/live/stop-orphaned", dependencies=[Depends(enforce_browser_origin)])
async def live_stop_orphaned(user: dict = Depends(require_auth)):
    """Finalize (save) the user's orphaned live session so they can start fresh.

    Used when a session lost connection and the user chooses 'stop it' instead of
    'resume'. Finalizes the existing session (saving whatever was transcribed) and
    clears the active-session block. Ownership is enforced via the JWT user id.
    """
    user_id = user.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    sid = live_svc.get_user_active_session(user_id)
    if not sid:
        return {"stopped": False, "reason": "No active session."}
    try:
        result = await asyncio.get_event_loop().run_in_executor(
            None, live_svc.finalize_session, sid
        )
        return {"stopped": True, "task_id": result.get("task_id"),
                "segment_count": result.get("segment_count", 0)}
    except Exception as e:
        logger.warning(f"[LiveWS] stop-orphaned failed for {sid}: {e}")
        # Best-effort: force-clear so the user isn't stuck even if finalize raised.
        try:
            live_svc.abort_session(sid)
        except Exception:
            pass
        return {"stopped": True, "task_id": None, "forced": True}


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
    # F-001 Phase 3: single-use ?ticket= (minted by POST /auth/ws-ticket) is
    # the ONLY WS auth path — raw JWTs no longer ride WS URLs (they ended up
    # in access logs and were XSS-stealable in the localStorage era).
    ticket = websocket.query_params.get("ticket")
    user_id = redeem_ws_ticket(ticket) if ticket else None
    if not user_id:
        await websocket.close(code=4001, reason="Invalid or expired ticket")
        return
    payload = {"sub": user_id, "via_ws_ticket": True}

    await websocket.accept()

    session_id = None
    aai_session = None
    aai_key_label = None  # set once a pooled AssemblyAI key is acquired; released in finally
    segments = []        # accumulated final segments
    elapsed_seconds = 0.0
    # Unique id for THIS WebSocket connection. Written to live:owner:{session_id}
    # so that if the client reconnects (resume), the new handler takes ownership
    # and this (old) handler's finally block will NOT finalize/abort a session
    # the new handler is actively using. "Owner handover" guard for reconnects.
    import uuid as _uuid
    connection_nonce = _uuid.uuid4().hex
    # AI coach state — set from the start message, read in on_final.
    # None/empty means the coach is disabled for this session.
    coach_mode: str = "off"
    coach_profile_id: Optional[str] = None
    # Live Translator (Feature 1) state — when coach_mode == "translator" these
    # hold the source + target language for per-segment translation.
    translator_source: str = ""       # source language NAME (for Ollama prompt)
    translator_target: str = ""       # target language NAME (for Ollama prompt)
    translator_source_code: str = ""  # source ISO code (for Whisper `language=`)
    # Chunked-Whisper STT buffer for translator mode (set below when applicable).
    # Translator uses Groq Whisper (99 languages incl. Tagalog), NOT AssemblyAI.
    translator_stt = None
    # Completeness-aware translation buffer (Whisper translator path only):
    # VAD flushes transcript fragments on short pauses; the accumulator waits
    # for a complete thought before translating. AAI-routed translator langs
    # keep the direct per-segment path.
    translator_accum = None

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
        if raw_mode in ("interview", "sales", "discovery", "translator"):
            coach_mode = raw_mode
        else:
            coach_mode = "off"
        raw_pid = start_data.get("coach_profile_id")
        if isinstance(raw_pid, str) and raw_pid.strip():
            coach_profile_id = raw_pid.strip()
        else:
            coach_profile_id = None

        # Live Translator: capture source + target languages. Only meaningful
        # when coach_mode == "translator"; ignored otherwise. If translator mode
        # is requested without a target language, fall back to "off" so we don't
        # spin up per-segment translation with nothing to translate to.
        if coach_mode == "translator":
            raw_src = start_data.get("source_lang")
            raw_tgt = start_data.get("target_lang")
            raw_src_code = start_data.get("source_lang_code")
            translator_source = raw_src.strip() if isinstance(raw_src, str) else ""
            translator_target = raw_tgt.strip() if isinstance(raw_tgt, str) else ""
            translator_source_code = raw_src_code.strip() if isinstance(raw_src_code, str) else ""
            if not translator_target:
                logger.warning("[LiveWS] translator mode without target_lang — disabling")
                coach_mode = "off"

        # Plain transcript / coach modes: optional spoken-language selection.
        # Only the AssemblyAI Universal-Streaming languages are offered (no
        # Whisper fallback here — that path is translator-only by design).
        # Absent/invalid codes fall back to the configured English default,
        # so old clients and the extension are unaffected.
        transcript_lang_code = ""
        if coach_mode != "translator":
            raw_tlc = start_data.get("transcript_lang_code")
            transcript_lang_code = raw_tlc.strip() if isinstance(raw_tlc, str) else ""

        # ── AI-assistant session admission (2026-07-16 tiers) ─────────────
        # interview/sales/discovery: Creator/Pro/trial = unlimited; Starter =
        # 5 preview sessions per week (weekly Creator upsell); below = off.
        # Live Translator mode is NOT the assistant — all paid tiers keep it.
        if coach_mode in ("interview", "sales", "discovery"):
            from app.services.access_control import assistant_session_access
            from app.services.user_service import get_user_profile, use_coach_preview
            try:
                access = assistant_session_access(get_user_profile(user_id))
            except Exception:
                access = "none"
            if access == "preview":
                preview = use_coach_preview(user_id)
                if preview["allowed"]:
                    await websocket.send_json({
                        "type": "coach_preview",
                        "used": preview["used"],
                        "limit": preview["limit"],
                        "remaining": preview["remaining"],
                        "message": (
                            f"Creator preview {preview['used']}/{preview['limit']} this week — "
                            f"the AI assistant is included on the Creator plan."
                        ),
                    })
                else:
                    await websocket.send_json({
                        "type": "coach_disabled",
                        "reason": "preview_exhausted",
                        "message": (
                            f"You've used your {preview['limit']} Creator previews this week. "
                            f"Upgrade to Creator for the unlimited AI assistant — "
                            f"recording continues without it."
                        ),
                    })
                    coach_mode = "off"
            elif access == "none":
                await websocket.send_json({
                    "type": "coach_disabled",
                    "reason": "coach_locked",
                    "message": (
                        "The AI assistant is available on Creator and Pro plans. "
                        "Recording continues without it."
                    ),
                })
                coach_mode = "off"

        # ── Create OR resume the billing session ──────────────────────────────
        # A reconnecting client passes resume=true + the existing session_id so
        # we re-attach to the SAME session (no new credit, no new slot, same
        # transcript) instead of starting fresh. resume_session validates
        # ownership + state; if it can't resume (expired/finalized/foreign) we
        # fall back to a fresh create_session so the user keeps recording.
        resumed = False
        want_resume = bool(start_data.get("resume")) and bool(start_data.get("session_id"))
        if want_resume:
            resume_info = live_svc.resume_session(start_data["session_id"], user_id)
            if resume_info:
                session_info = resume_info
                session_id = resume_info["session_id"]
                resumed = True
                logger.info(f"[LiveWS] Resumed session {session_id} for user {user_id}")

        if not resumed:
            try:
                session_info = live_svc.create_session(
                    user_id, coach_mode=coach_mode, coach_profile_id=coach_profile_id
                )
                session_id = session_info["session_id"]
            except ValueError as e:
                await _send_error(websocket, str(e))
                await websocket.close(code=4003, reason="Cannot start session")
                return

        # ── STT engine selection ──────────────────────────────────────────────
        # Translator mode: languages AssemblyAI Universal-Streaming Multilingual
        # supports get true streaming (sub-second) STT; everything else (incl.
        # Tagalog) stays on chunked Groq Whisper (~99 languages) — that fallback
        # is deliberate, do not regress it. The language→engine decision lives
        # in stt_routing (SHARED with the TTS Translator WS — change it there).
        from app.services.stt_routing import use_whisper_for_translator, aai_speech_model_for
        use_whisper_translator = (
            coach_mode == "translator" and use_whisper_for_translator(translator_source_code)
        )
        # Non-English AAI sessions need the multilingual model — the configured
        # default (.env) is universal-streaming-english. Applies to translator
        # sessions (source language) AND plain/coach sessions (the new
        # transcript_lang_code picker); aai_speech_model_for returns None for
        # English or anything outside the AAI-6, keeping the English default.
        aai_model_override = aai_speech_model_for(
            translator_source_code if coach_mode == "translator" else transcript_lang_code
        )

        aai_pool = None
        if not use_whisper_translator:
            # ── Connect to AssemblyAI ─────────────────────────────────────────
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
        # On resume, continue the ORIGINAL session clock so elapsed time and
        # segment timestamps stay consistent across the reconnect; otherwise
        # start from now.
        session_start = float(session_info.get("started_at")) if resumed and session_info.get("started_at") \
            else time.time()
        last_partial_text = None  # Track the most recent interim text

        # Claim ownership of this session for this connection (handover guard).
        live_svc.set_session_owner(session_id, connection_nonce)

        def on_partial(text: str):
            nonlocal last_partial_text
            last_partial_text = text
            asyncio.create_task(_safe_send(websocket, {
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
                # Durable write: persist each segment to Redis the moment it is
                # finalized, so a drop/crash can't lose already-spoken transcript.
                # The in-memory `segments` list is kept only for the coach's
                # rolling context window below; Redis is the source of truth that
                # finalize_session reads from.
                live_svc.persist_segment(session_id, seg)

            asyncio.create_task(_safe_send(websocket, {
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

            # ── Live Translator fire-and-forget (Feature 1) ──────────────
            # Translates EVERY finalized segment (no cooldown — you can't skip
            # what the other person said). Also fire-and-forget + error-swallowing
            # so a translation failure can never break the transcript stream.
            elif coach_mode == "translator":
                sid = session_id or ""
                if translator_accum is not None:
                    # The speaker is already talking in the target language —
                    # nothing to translate. Without this, a →English session in
                    # which someone speaks English produced a panel entry whose
                    # "translation" was an exact copy of its own source text,
                    # one Ollama call per line. The transcript panel already
                    # shows the words; the translation panel stays quiet.
                    if translator_stt is not None and translator_service.is_already_target_language(
                        translator_stt.last_detected_language, translator_target,
                        text, translator_source,
                    ):
                        pass
                    else:
                        # Whisper path: buffer fragments; translate complete
                        # thoughts (append is sync so the buffer never races the
                        # task scheduling; process() judges + translates in one
                        # Ollama call and swallows all errors).
                        #
                        # last_cut_forced tells the accumulator this chunk was
                        # sliced by the STT latency cap while the speaker was
                        # still mid-sentence, so it should wait for the rest
                        # instead of translating half a sentence on its own.
                        translator_accum.append(
                            text, elapsed,
                            mid_sentence=bool(
                                translator_stt is not None and translator_stt.last_cut_forced
                            ),
                        )
                        asyncio.create_task(translator_accum.process())
                else:
                    # AAI-routed translator languages: unchanged direct path.
                    asyncio.create_task(translator_service.maybe_translate_segment(
                        websocket=websocket,
                        session_id=sid,
                        text=text,
                        source_lang=translator_source,
                        target_lang=translator_target,
                        elapsed_seconds=elapsed,
                    ))

        def on_aai_error(msg: str):
            # Cool this key off if AssemblyAI rejects it (auth/limit), so a bad
            # or maxed-out key drops out of rotation for other sessions.
            lowered = (msg or "").lower()
            if any(t in lowered for t in ("401", "403", "unauthorized", "forbidden", "limit", "exceed")):
                aai_pool.report_auth_failure(aai_key_label)
            asyncio.create_task(_send_error(websocket, msg))

        if use_whisper_translator:
            # Translator mode: no AssemblyAI. Build the chunked-Whisper buffer;
            # PCM is fed to it in the receive loop and transcripts are emitted
            # via on_final(text, ...) on each flush (reusing the same segment
            # pipeline as the AAI path).
            from app.services.live_translator_stt import LiveTranslatorSTT
            translator_stt = LiveTranslatorSTT(language_code=translator_source_code)
            translator_accum = translator_service.TranslationAccumulator(
                websocket=websocket,
                session_id=session_id or "",
                source_lang=translator_source,
                target_lang=translator_target,
            )
            logger.info(
                f"[LiveWS] Translator session {session_id} using Groq Whisper "
                f"(lang={translator_source_code or 'auto'}) for user {user_id}"
            )
        else:
            aai_session = AssemblyAIRealtimeSession(
                on_partial=on_partial,
                on_final=on_final,
                on_error=on_aai_error,
                api_key=aai_key,
                speech_model=aai_model_override,
            )
            if aai_model_override:
                logger.info(
                    f"[LiveWS] Session {session_id} using AAI model "
                    f"{aai_model_override} (lang={transcript_lang_code or translator_source_code})"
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
        # `resumed: true` tells the client this is a reconnect to the SAME
        # session — it should keep its existing transcript on screen, not reset.
        # `segments` carries the already-persisted transcript so a client that
        # lost its in-memory state (page refresh) can restore the panel; the
        # same-page reconnect path simply ignores it (it kept its own copy).
        ready_payload = {
            "type": "ready",
            "session_id": session_id,
            "resumed": resumed,
            "credit_type": session_info["credit_type"],
            "minutes_per_credit": session_info["minutes_per_credit"],
            "credits_remaining": session_info["credits_remaining"],
            "credits_consumed": session_info["credits_consumed"],
        }
        if resumed:
            try:
                ready_payload["segments"] = live_svc.get_all_segments(session_id)
            except Exception as e:  # noqa: BLE001 — replay is best-effort
                logger.warning(f"[LiveWS] segment replay failed for {session_id}: {e}")
        await websocket.send_json(ready_payload)

        engine = "Groq Whisper (translator)" if use_whisper_translator else "AssemblyAI"
        logger.info(f"[LiveWS] {engine} session {session_id} started for user {user_id}")



        # ── Main loop: receive PCM audio from client ───────────────────────────
        last_ttl_refresh = 0.0  # tracks last Redis TTL heartbeat (epoch seconds)
        # True ONLY when the user explicitly clicks Stop. An unexpected drop
        # (network blip, api restart/deploy) leaves this False so the handler
        # does NOT finalize — the session stays alive in Redis for a reconnect
        # to resume (or for the heartbeat TTL + sweep to finalize if no one
        # comes back). This is what makes a session survive a deploy.
        explicit_stop = False
        # Server→client keepalive: on each receive timeout we send a `ping` so
        # the client always has a recent "connection is alive" signal even during
        # silence. This is what lets the client detect a HALF-OPEN socket (e.g.
        # WiFi dropped: audio still flows OUT but nothing comes back, and the
        # browser never fires onclose) and trigger a reconnect. We only give up
        # after MAX_RECEIVE_SILENCE_SEC of total silence (truly dead client).
        last_recv = time.time()
        MAX_RECEIVE_SILENCE_SEC = 30
        # Server→client keepalive cadence. The ping MUST fire on wall-clock time,
        # NOT only when the receive loop times out: during active transcription the
        # client streams PCM continuously, so receive() never times out and the old
        # timeout-only ping never fired — the client's 18s liveness watchdog then
        # false-tripped ("connection looks dead") and force-reconnected during quiet
        # audio passages. Pinging every ~8s regardless keeps that watchdog fed.
        last_ping = time.time()
        PING_INTERVAL_SEC = 8

        async def maybe_ping() -> bool:
            """Send a keepalive ping if the interval has elapsed. Returns False if
            the socket is dead (send failed) so the caller can break."""
            nonlocal last_ping
            if time.time() - last_ping < PING_INTERVAL_SEC:
                return True
            try:
                await websocket.send_json({"type": "ping"})
                last_ping = time.time()
                return True
            except Exception:
                logger.info(f"[LiveWS] Session {session_id}: ping failed — connection dead")
                return False

        while True:
            try:
                message = await asyncio.wait_for(
                    websocket.receive(),
                    timeout=10,
                )
                last_recv = time.time()
                # Ping on cadence even while audio is flowing (receive never times
                # out under a continuous PCM stream).
                if not await maybe_ping():
                    break
            except asyncio.TimeoutError:
                # No data for 10s — keep the connection alive with a ping, unless
                # we've been totally silent past the max (truly dead client).
                if time.time() - last_recv >= MAX_RECEIVE_SILENCE_SEC:
                    logger.info(f"[LiveWS] Session {session_id}: silent > {MAX_RECEIVE_SILENCE_SEC}s — closing")
                    break
                if not await maybe_ping():
                    break
                continue

            # Starlette delivers a disconnect as a message dict; calling
            # receive() again after it raises "Cannot call receive once a
            # disconnect message has been received". Detect it and break cleanly.
            if message.get("type") == "websocket.disconnect":
                logger.info(f"[LiveWS] Session {session_id}: client disconnected (drop)")
                break

            # Text control messages
            if "text" in message:
                try:
                    text_data = json.loads(message["text"])
                    if text_data.get("type") == "stop":
                        logger.info(f"[LiveWS] Session {session_id}: stop requested")
                        explicit_stop = True
                        # Acknowledge IMMEDIATELY, before the shutdown work.
                        # Everything after this break — the Whisper tail flush,
                        # the accumulator's forced translate, content-type
                        # detection, the Supabase write — can take tens of
                        # seconds on a translator session, and the client used
                        # to sit in silence through all of it and time out
                        # (see the stopping-timeout note in
                        # useLiveTranscription.ts). One byte here tells it the
                        # server heard the stop and is working.
                        try:
                            await websocket.send_json({
                                "type": "saving",
                                "message": "Saving transcript…",
                            })
                        except Exception:
                            pass
                        break
                except (json.JSONDecodeError, TypeError):
                    pass
                continue

            # Binary = raw PCM16 audio.
            if "bytes" in message and message["bytes"]:
                audio_bytes = message["bytes"]
                if len(audio_bytes) < 32:
                    continue
                if use_whisper_translator:
                    # Translator: buffer PCM, transcribe in chunks via Whisper.
                    translator_stt.add_audio(audio_bytes)
                    if translator_stt.should_flush():
                        chunk_text = await asyncio.to_thread(translator_stt.flush)
                        if chunk_text:
                            on_final(chunk_text, 0.0, 0.0)
                else:
                    # Forward directly to AssemblyAI (all other live modes).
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
                            explicit_stop = True  # genuinely over — finalize now
                            break
                except Exception as e:
                    logger.warning(f"[LiveWS] Credit check error: {e}")

        # ── Terminate AssemblyAI session (flush final transcripts) ────────────
        if aai_session:
            await aai_session.terminate()
            await asyncio.sleep(0.5)  # Brief wait for any last finals
            aai_session = None

        # ── Flush the last buffered translator audio (Whisper path) ───────────
        # On stop/drop, transcribe whatever remains in the buffer so the user's
        # final words aren't lost. Best-effort; never raises.
        if translator_stt is not None and translator_stt.has_pending():
            try:
                tail_text = await asyncio.to_thread(translator_stt.flush)
                if tail_text:
                    on_final(tail_text, 0.0, 0.0)
            except Exception as e:
                logger.warning(f"[LiveWS] translator tail flush failed: {e}")

        # ── Forced-translate any buffered translator text before close ────────
        # The accumulator may still hold an "incomplete" thought; don't leave
        # the user's final words untranslated (never raises).
        if translator_accum is not None:
            await translator_accum.finalize()

        # ── Commit any remaining partial text that wasn't finalized ───────────
        # AssemblyAI may not flush the last partial as a final before terminate.
        # If there's still uncommitted partial text, persist it so the user
        # doesn't lose their last spoken words. (Final segments were already
        # persisted live in on_final via persist_segment — only this trailing
        # partial still needs writing here, so we do NOT re-push the whole list.)
        if last_partial_text and last_partial_text.strip():
            elapsed = round(time.time() - session_start, 2)
            seg = {
                "start": elapsed,
                "end": round(elapsed + max(1.0, len(last_partial_text.split()) * 0.35), 2),
                "text": last_partial_text.strip(),
                "elapsed": elapsed,
            }
            live_svc.persist_segment(session_id, seg)
            logger.info(f"[LiveWS] Session {session_id}: committed remaining partial text ({len(last_partial_text)} chars)")

        # ── Finalize billing session ──────────────────────────────────────────
        # ONLY finalize on an explicit user Stop (or credit depletion). On an
        # unexpected exit (timeout / drop / api restart) we leave the session in
        # Redis with status='recording' so a reconnect can RESUME it; if no one
        # reconnects, the heartbeat TTL lapses and the stale-session sweep
        # finalizes it. This is what lets a session survive a network blip OR a
        # deploy without losing/splitting the transcript.
        # NOTE: segments are already in Redis (persisted live in on_final), so
        # finalize_session just reads them via get_all_segments — no bulk push.
        if session_id and not explicit_stop:
            logger.info(f"[LiveWS] Session {session_id}: connection ended without explicit "
                        f"stop — leaving session alive for reconnect/sweep (NOT finalizing).")
            session_id = None  # don't run the finalize block; don't touch the session

        if session_id:
            try:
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

        # Finalize billing session if not already done — BUT only if this
        # connection is still the session owner. If the client reconnected
        # (resume), a newer handler now owns the session; this stale handler
        # must NOT finalize/abort it out from under the active one.
        if session_id and not live_svc.is_session_owner(session_id, connection_nonce):
            logger.info(f"[LiveWS] Session {session_id}: ownership handed over to a "
                        f"reconnect — skipping finalize in the old handler.")
            session_id = None  # prevent the finalize block below from running

        # Session disposition on an UNEXPECTED exit (drop / disconnect / restart):
        #   - <10s session  -> abort (genuine abandon; nothing worth keeping).
        #   - otherwise      -> LEAVE IT ALIVE. Do NOT finalize. A reconnect can
        #     resume it; if none comes, the rolling heartbeat TTL lapses and the
        #     stale-session sweep finalizes it. This is the grace window that
        #     lets a session survive a network blip OR an api restart/deploy.
        # (Explicit stop / credit depletion already finalized above and cleared
        # session_id, so reaching here means this was an unexpected exit.)
        if session_id:
            try:
                import time as _time
                from app.services.redis_service import get_redis_client

                session = live_svc.get_session(session_id)
                if session and session.get("status") in ("recording", "stopping"):
                    started_at = float(session.get("started_at", 0))
                    real_elapsed = _time.time() - started_at if started_at else 0

                    if real_elapsed < 10:
                        live_svc.abort_session(session_id)
                        logger.info(f"[LiveWS] Session {session_id} aborted (< 10s)")
                    else:
                        # Refresh the TTL so the session comfortably outlives a
                        # deploy/restart window, then leave it for resume/sweep.
                        live_svc.refresh_session_ttl(session_id)
                        logger.info(f"[LiveWS] Session {session_id}: connection dropped "
                                    f"(not an explicit stop) — left ALIVE for reconnect/sweep.")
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
