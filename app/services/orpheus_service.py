"""Groq Orpheus text-to-speech (Feature 2 voice button + Feature 3 replies).

Uses the existing GROQ_API_KEY pool + `groq` SDK — no new vendor/key.
Orpheus is ENGLISH-ONLY (`canopylabs/orpheus-v1-english`); callers must gate
non-English text before calling. Returns WAV bytes.
"""
import logging
from typing import Optional

from app.config import settings
from app.services.groq_key_pool import GroqKeyPool

logger = logging.getLogger(__name__)


class OrpheusError(Exception):
    """Raised when TTS synthesis fails."""


_pool = GroqKeyPool()


def synthesize(text: str, voice: Optional[str] = None) -> bytes:
    """Synthesize `text` to speech (WAV bytes) via Groq Orpheus.

    Args:
        text: The text to speak. Truncated to MAX_TTS_CHARS to bound cost.
        voice: Orpheus voice id; defaults to settings.GROQ_ORPHEUS_VOICE.

    Returns:
        WAV audio bytes.

    Raises:
        OrpheusError: on empty input or synthesis failure.
    """
    from groq import Groq

    cleaned = (text or "").strip()
    if not cleaned:
        raise OrpheusError("No text to synthesize")

    # Cost guard: cap characters so a single press can't run away.
    if len(cleaned) > settings.MAX_TTS_CHARS:
        cleaned = cleaned[: settings.MAX_TTS_CHARS]

    voice = voice or settings.GROQ_ORPHEUS_VOICE
    api_key = _pool.acquire_key(max_wait=30.0)
    try:
        client = Groq(api_key=api_key)
        resp = client.audio.speech.create(
            model=settings.GROQ_ORPHEUS_MODEL,
            voice=voice,
            input=cleaned,
            response_format="wav",
        )
        # groq SDK returns a response whose bytes are read via .read();
        # fall back to .content for older client shapes.
        if hasattr(resp, "read"):
            data = resp.read()
        elif hasattr(resp, "content"):
            data = resp.content
        else:
            data = bytes(resp)  # last resort
        if not data:
            raise OrpheusError("Orpheus returned empty audio")
        return data
    except Exception as e:
        # Cool the key on rate-limit so it drops out of rotation.
        msg = str(e).lower()
        if "429" in msg or "rate" in msg or "limit" in msg:
            _pool.report_429(api_key)
        logger.error(f"[Orpheus] synthesis failed: {e}")
        raise OrpheusError(f"Speech synthesis failed: {e}") from e
