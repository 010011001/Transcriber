"""TTS Translator live-transcribe WebSocket (Feature 2 live-text).

Streams a LIVE transcript of what the user is saying, so they see the text
appear as they speak (before translating). Reuses the Live Translator's
chunked-Whisper engine (`LiveTranslatorSTT`) — Groq Whisper, ~99 languages.

Deliberately LIGHTWEIGHT vs /ws/live and /ws/voice-agent:
  - NO billing here — the capture itself is billed (TTS_CAPTURE_CREDIT_COST)
    by the REST /translate-text//process step after a successful capture; this
    WS only GATES entry: paid credits required (trial users ride free credits),
    so post-trial free users can't stream transcription for free.
  - NO AssemblyAI, NO Ollama, NO TTS here — just PCM16 -> Whisper -> transcript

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

        from app.services.live_translator_stt import LiveTranslatorSTT
        # Short chunks + a small overlap tail: the transcript shows up fast
        # and words straddling a chunk boundary aren't clipped.
        stt = LiveTranslatorSTT(
            language_code=source_code,
            chunk_seconds=settings.TTS_LIVE_CHUNK_SECONDS,
            overlap_seconds=settings.TTS_LIVE_OVERLAP_SECONDS,
        )
        logger.info(f"[TtsTransWS] live transcribe started (lang={source_code or 'auto'}) for {user_id}")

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
        # Flush the tail so the user's last words aren't dropped.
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
