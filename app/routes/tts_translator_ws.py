"""TTS Translator live-transcribe WebSocket (Feature 2 live-text).

Streams a LIVE transcript of what the user is saying, so they see the text
appear as they speak (before translating). Same dual-STT routing as the Live
Translator (shared decision in `stt_routing`): the 6 AssemblyAI Universal-
Streaming languages get true streaming; everything else uses the Live
Translator's VAD-endpointed chunked-Whisper engine (`LiveTranslatorSTT`).

Deliberately LIGHTWEIGHT vs /ws/live and /ws/voice-agent:
  - NO billing here — the capture itself is billed (TTS_CAPTURE_CREDIT_COST)
    by the REST /translate-text//process step after a successful capture; this
    WS only GATES entry: paid credits required (trial users ride free credits),
    so post-trial free users can't stream transcription for free.
  - NO Ollama, NO TTS here — just PCM16 -> STT -> transcript.
  ⚠️ AAI-routed sessions DO cost per connection-hour on the AssemblyAI side
    even though this preview is unbilled — TTS_TRANSLATOR_AAI_ROUTING=false
    reverts those languages to the free Groq Whisper path.

Protocol:
  connect  /ws/tts-translator?token=JWT
  client → {type:"start", source_lang_code?}   (ISO code for Whisper; optional)
  client → binary PCM16 mono 16kHz frames
  server → {type:"transcript", text}            (one per flushed chunk)
  client → {type:"stop"}  → server flushes the tail, sends final transcript, closes
"""
import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.middleware.auth import decode_token
from app.services.ws_ticket_service import redeem_ws_ticket

logger = logging.getLogger(__name__)

router = APIRouter()


async def _safe_send(websocket: WebSocket, payload: dict) -> None:
    try:
        await websocket.send_json(payload)
    except Exception as e:
        logger.warning(f"[TtsTransWS] send '{payload.get('type', '?')}' failed: {e}")


@router.websocket("/ws/tts-translator")
async def tts_translator_ws(websocket: WebSocket):
    # ── Auth (decode BEFORE accept) ────────────────────────────────────
    # F-001: single-use ?ticket= first; legacy ?token= JWT until Phase 3.
    ticket = websocket.query_params.get("ticket")
    if ticket:
        ticket_user = redeem_ws_ticket(ticket)
        if not ticket_user:
            await websocket.close(code=4001, reason="Invalid or expired ticket")
            return
        payload = {"sub": ticket_user, "via_ws_ticket": True}
    else:
        token = websocket.query_params.get("token")
        if not token:
            await websocket.close(code=4001, reason="Missing auth token")
            return
        try:
            payload = decode_token(token)
        except Exception as e:
            logger.warning(f"[TtsTransWS] invalid token: {e}")
            await websocket.close(code=4001, reason="Invalid auth token")
            return
    user_id = payload.get("sub")
    if not user_id:
        await websocket.close(code=4001, reason="Invalid token payload")
        return

    await websocket.accept()

    # ── Credit gate (paid-only billing 2026-07-05) ─────────────────────
    # The capture bills TTS_CAPTURE_CREDIT_COST via the REST step, but gate
    # here too so users without a usable balance can't stream transcription.
    from app.config import settings
    from app.services.user_service import (
        get_available_credits,
        get_paid_credits,
        get_user_profile,
        has_active_trial,
    )
    cost = settings.TTS_CAPTURE_CREDIT_COST
    try:
        trial = has_active_trial(get_user_profile(user_id))
        available = get_available_credits(user_id) if trial else get_paid_credits(user_id)
    except Exception as e:
        logger.error(f"[TtsTransWS] credit check failed for {user_id}: {e}")
        available = 0.0
    if available < cost:
        await _safe_send(websocket, {
            "type": "error",
            "message": f"TTS Translator needs {cost} credit(s) per capture. "
                       "Please add credits or upgrade your plan to use it.",
        })
        await websocket.close(code=4003, reason="Insufficient credits")
        return

    stt = None
    aai_session = None
    aai_pool = None
    aai_key_label = None
    try:
        # ── Start message ──────────────────────────────────────────────
        start_msg = await asyncio.wait_for(websocket.receive_text(), timeout=30)
        start_data = json.loads(start_msg)
        if start_data.get("type") != "start":
            await _safe_send(websocket, {"type": "error", "message": "Expected {type:'start'}"})
            await websocket.close(code=4002)
            return

        raw_code = start_data.get("source_lang_code")
        source_code = raw_code.strip() if isinstance(raw_code, str) else ""

        # ── STT engine: SAME routing decision as Live Translator ────────
        # The 6 AssemblyAI Universal-Streaming languages get true streaming;
        # everything else uses the VAD-endpointed Groq Whisper path. The
        # decision lives in stt_routing (shared with live.py). ⚠️ AAI routing
        # adds a real per-connection-hour AssemblyAI cost to this otherwise
        # free preview — kill switch: TTS_TRANSLATOR_AAI_ROUTING=false.
        from app.services.stt_routing import use_whisper_for_translator, aai_speech_model_for

        if settings.TTS_TRANSLATOR_AAI_ROUTING and not use_whisper_for_translator(source_code):
            # ANY failure here falls back to Whisper — the preview must keep
            # working even with no AAI capacity.
            try:
                from app.services.assemblyai_service import AssemblyAIRealtimeSession
                from app.services.assemblyai_key_pool import get_assemblyai_key_pool

                aai_pool = get_assemblyai_key_pool()
                aai_key, aai_key_label = aai_pool.acquire_key()

                def _on_final(text: str, _start: float, _end: float = 0.0) -> None:
                    if text:
                        asyncio.create_task(_safe_send(websocket, {"type": "transcript", "text": text}))

                aai_session = AssemblyAIRealtimeSession(
                    on_partial=lambda _t: None,  # preview protocol sends finals only
                    on_final=_on_final,
                    on_error=lambda msg: logger.warning(f"[TtsTransWS] AAI error: {msg}"),
                    api_key=aai_key,
                    speech_model=aai_speech_model_for(source_code),
                )
                if not await aai_session.connect():
                    aai_pool.report_auth_failure(aai_key_label)
                    aai_pool.release_key(aai_key_label)
                    aai_key_label = None
                    aai_session = None
            except Exception as e:
                logger.warning(f"[TtsTransWS] AAI route unavailable, falling back to Whisper: {e}")
                if aai_pool is not None and aai_key_label:
                    try:
                        aai_pool.release_key(aai_key_label)
                    except Exception:
                        pass
                aai_key_label = None
                aai_session = None

        if aai_session is None:
            from app.services.live_translator_stt import LiveTranslatorSTT
            # SHARED configuration with Live Translator (live.py): VAD
            # endpointing, overlap, dedup and context prompt all come from the
            # class's env-tunable defaults (TRANSLATOR_VAD_*, TRANSLATOR_
            # OVERLAP_SECONDS…). Do NOT pass per-feature overrides here — the
            # old TTS_LIVE_CHUNK/OVERLAP args silently disabled the VAD fix
            # (a 1.5s forced cut fired before any pause could be detected).
            stt = LiveTranslatorSTT(language_code=source_code)

        engine = "AssemblyAI" if aai_session is not None else "Groq Whisper"
        logger.info(f"[TtsTransWS] live transcribe started ({engine}, lang={source_code or 'auto'}) for {user_id}")

        await _safe_send(websocket, {"type": "ready"})

        # ── Receive loop ───────────────────────────────────────────────
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive(), timeout=30)
            except asyncio.TimeoutError:
                # Idle too long — close cleanly.
                break

            if message.get("type") == "websocket.disconnect":
                break

            if message.get("bytes") is not None:
                pcm = message["bytes"]
                if len(pcm) < 32:
                    continue
                if aai_session is not None:
                    await aai_session.send_audio(pcm)
                else:
                    stt.add_audio(pcm)
                    if stt.should_flush():
                        text = await asyncio.to_thread(stt.flush)
                        if text:
                            await _safe_send(websocket, {"type": "transcript", "text": text})
            elif message.get("text") is not None:
                try:
                    data = json.loads(message["text"])
                except Exception:
                    continue
                if data.get("type") == "stop":
                    break

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.error(f"[TtsTransWS] session error: {e}")
    finally:
        # AAI path: terminate flushes the last turns as finals; brief wait so
        # they reach _on_final before we close.
        if aai_session is not None:
            try:
                await aai_session.terminate()
                await asyncio.sleep(0.5)
            except Exception:
                pass
        if aai_pool is not None and aai_key_label:
            try:
                aai_pool.release_key(aai_key_label)
            except Exception:
                pass
        # Whisper path: flush the tail so the user's last words aren't dropped.
        if stt is not None and stt.has_pending():
            try:
                tail = await asyncio.to_thread(stt.flush)
                if tail:
                    await _safe_send(websocket, {"type": "transcript", "text": tail})
            except Exception:
                pass
        try:
            await _safe_send(websocket, {"type": "done"})
            await websocket.close()
        except Exception:
            pass
