"""TTS Translator (Feature 2).

A record-then-process tool: user records/uploads a short audio clip, we
transcribe it with Groq Whisper, translate it with Ollama, and return TEXT.
Then, on demand, a voice button synthesizes the (English) translation with
Groq Orpheus for a flat TTS_PRESS_CREDIT_COST charge.

Billing (paid-only model, 2026-07-05): every charge bills PAID credits
(pro -> basic); active-trial users are the exception and bill free credits.
Post-trial free users therefore get 402 — that's the free-tier gate.

Endpoints (all require auth):
    POST /api/tts-translator/process        — audio -> texts   (TTS_CAPTURE_CREDIT_COST on success)
    POST /api/tts-translator/translate-text — live-WS capture  (TTS_CAPTURE_CREDIT_COST on success)
    POST /api/tts-translator/speak          — {text} -> WAV    (TTS_PRESS_CREDIT_COST on success)
"""
import logging
import os
import tempfile
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.config import settings
from app.middleware.auth import require_auth

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tts-translator", tags=["tts-translator"])

# Audio the browser MediaRecorder / uploads may send.
_ALLOWED_EXTS = {".webm", ".ogg", ".wav", ".mp3", ".m4a", ".mp4", ".flac", ".oga"}
_MAX_CLIP_BYTES = 25 * 1024 * 1024  # 25 MB — short clips only


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1)
    voice: str | None = None


class ProcessResponse(BaseModel):
    source_text: str
    translated_text: str
    source_language: str
    source_language_code: str
    target_language: str


class TranslateTextRequest(BaseModel):
    text: str = Field(..., min_length=1)
    target_language: str = Field(..., min_length=1)


class TranslateTextResponse(BaseModel):
    translated_text: str


def _require_tts_tier(user_id: str) -> None:
    """403 unless the user's tier includes the TTS Translator (Creator/Pro or
    active trial). Centralized in access_control (2026-07-16 tier matrix)."""
    from app.services.user_service import get_user_profile
    from app.services.access_control import can_access, Service
    try:
        profile = get_user_profile(user_id)
    except Exception:
        profile = {"subscription_tier": "free"}
    if not can_access(profile, Service.TTS_TRANSLATOR):
        raise HTTPException(status_code=403, detail={
            "error": "tts_translator_locked",
            "message": "TTS Translator is available on Creator, Pro, or during your free trial. Upgrade to unlock.",
            "upgrade_url": "/pricing",
        })


def _require_credits(user_id: str, cost: float, what: str) -> None:
    """402 unless the user's usable pools cover `cost`.

    2026-07-16 billing: TTS charges drain trial → sub → addon (never the
    daily file/URL pool) — get_paid_credits covers all three.
    """
    if cost <= 0:
        return
    from app.services.user_service import get_paid_credits
    available = get_paid_credits(user_id)
    if available < cost:
        raise HTTPException(status_code=402, detail={
            "error": "insufficient_credits",
            "message": f"Not enough credits. {what} needs {cost:g} credit(s) but you have {round(available, 1)} usable for it.",
        })


def _charge(user_id: str, cost: float) -> None:
    """Deduct after success (trial → sub → addon via the central engine)."""
    if cost <= 0:
        return
    from app.services.user_service import consume_transcription_credit
    try:
        consume_transcription_credit(user_id, amount=cost)
    except ValueError as e:
        # Race: balance dropped between the check and here.
        raise HTTPException(status_code=402, detail={
            "error": "insufficient_credits",
            "message": str(e),
        })


@router.post("/translate-text", response_model=TranslateTextResponse)
async def translate_text(body: TranslateTextRequest, user: dict = Depends(require_auth)):
    """Translate already-transcribed text (from the live WS) to the target language.

    This completes a capture, so it charges TTS_CAPTURE_CREDIT_COST — deducted
    only AFTER a successful translation, so a failure never bills the user.
    Used by the live-streaming TTS Translator: the WS provides the live transcript,
    then this translates the final text once the user stops speaking.
    """
    user_id = user["sub"]
    _require_tts_tier(user_id)
    cost = settings.TTS_CAPTURE_CREDIT_COST
    _require_credits(user_id, cost, "Audio capture")

    try:
        from app.services.ollama_processor import OllamaProcessor
        from app.services.translator_service import _clean_translation
        raw, _, _ = OllamaProcessor().translate(body.text, body.target_language)
        translated = _clean_translation(raw, body.target_language)
    except Exception as e:
        logger.error(f"[tts-translator] translate-text failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to translate text")

    _charge(user_id, cost)
    return TranslateTextResponse(translated_text=translated)


@router.post("/process", response_model=ProcessResponse)
async def process(
    file: UploadFile = File(...),
    target_language: str = Form(...),
    user: dict = Depends(require_auth),
):
    """Transcribe (Groq Whisper) + translate (Ollama).

    Charges TTS_CAPTURE_CREDIT_COST — deducted only AFTER a successful
    transcribe+translate, so a failed capture never bills the user.
    """
    user_id = user["sub"]
    _require_tts_tier(user_id)
    cost = settings.TTS_CAPTURE_CREDIT_COST
    _require_credits(user_id, cost, "Audio capture")

    filename = file.filename or "clip.webm"
    ext = os.path.splitext(filename)[1].lower()
    if ext and ext not in _ALLOWED_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported audio type: {ext}")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty audio file")
    if len(data) > _MAX_CLIP_BYTES:
        raise HTTPException(status_code=413, detail="Clip too large (max 25 MB)")

    tmp_path = None
    try:
        # Groq Whisper reads from a file path.
        suffix = ext or ".webm"
        fd, tmp_path = tempfile.mkstemp(suffix=suffix, prefix=f"tts_{uuid.uuid4().hex[:8]}_")
        with os.fdopen(fd, "wb") as f:
            f.write(data)

        from app.services.groq_whisper import GroqWhisperService
        whisper = GroqWhisperService()
        segments = whisper.transcribe_audio(tmp_path, skip_lyrics_retry=True)
        source_text = " ".join(s.get("text", "") for s in segments).strip()

        if not source_text:
            raise HTTPException(status_code=422, detail="Could not transcribe any speech from the clip")

        # Detect the source language (best-effort — display only).
        from app.services.synthesis_service import detect_transcript_language
        try:
            det = detect_transcript_language(source_text)
            src_lang = det.get("language", "Unknown")
            src_code = det.get("code", "??")
        except Exception:
            src_lang, src_code = "Unknown", "??"

        # Translate to the requested target language via Ollama, reusing the
        # translator service's output cleaner so the prompt echo is stripped.
        from app.services.ollama_processor import OllamaProcessor
        from app.services.translator_service import _clean_translation
        raw, _, _ = OllamaProcessor().translate(source_text, target_language)
        translated = _clean_translation(raw, target_language)

        # Successful capture — bill it.
        _charge(user_id, cost)

        return ProcessResponse(
            source_text=source_text,
            translated_text=translated,
            source_language=src_lang,
            source_language_code=src_code,
            target_language=target_language,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[tts-translator] process failed: {e}")
        raise HTTPException(status_code=500, detail="Failed to process audio")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


@router.post("/speak")
async def speak(body: SpeakRequest, user: dict = Depends(require_auth)):
    """Synthesize the (English) translation via Groq Orpheus.

    2026-07-16 billing: Speak is INCLUDED in the capture credit —
    TTS_PRESS_CREDIT_COST defaults to 0, so playback is free (the env can
    re-enable a per-press charge).
    """
    from app.services.orpheus_service import synthesize, OrpheusError, ORPHEUS_VOICES

    # Validate the requested voice BEFORE any credit work — reject unknown
    # values loudly instead of silently substituting the default.
    voice = (body.voice or "").strip().lower() or None
    if voice is not None and voice not in ORPHEUS_VOICES:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown voice '{body.voice}'. Available: {', '.join(ORPHEUS_VOICES)}",
        )

    user_id = user["sub"]
    _require_tts_tier(user_id)
    cost = settings.TTS_PRESS_CREDIT_COST
    _require_credits(user_id, cost, "Voice playback")

    try:
        audio = synthesize(body.text, voice=voice)
    except OrpheusError as e:
        raise HTTPException(status_code=502, detail=str(e))

    # Charge only after success (no-op while TTS_PRESS_CREDIT_COST is 0).
    _charge(user_id, cost)

    return Response(
        content=audio,
        media_type="audio/wav",
        headers={"X-Credits-Charged": str(cost)},
    )
