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


# The 6 voices canopylabs/orpheus-v1-english ships (3 female-, 3 male-
# presenting). All are included in the same per-character price, and the
# per-account model-terms acceptance gate applies at the MODEL level, so any
# key that can speak one voice can speak all of them (verified 2026-07-08).
ORPHEUS_VOICES = ("autumn", "diana", "hannah", "austin", "daniel", "troy")


_pool = GroqKeyPool()


def _normalize_wav(data: bytes) -> bytes:
    """Rewrite streaming-style WAV headers so strict decoders accept them.

    Groq Orpheus streams its WAV: the RIFF and `data` chunk sizes are the
    0xFFFFFFFF "unknown length" placeholder. Desktop browsers tolerate that,
    but Android Chrome's decoder rejects it (MediaError code 4 on playback).
    Fix: set the RIFF size to the real file size and clamp any chunk whose
    declared size is the placeholder / overflows the actual payload.
    Returns the input unchanged if it isn't RIFF/WAVE or is too short.
    """
    import struct

    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return data
    out = bytearray(data)
    struct.pack_into("<I", out, 4, len(out) - 8)
    pos = 12
    while pos + 8 <= len(out):
        declared = struct.unpack_from("<I", out, pos + 4)[0]
        remaining = len(out) - (pos + 8)
        if declared > remaining:
            struct.pack_into("<I", out, pos + 4, remaining)
            declared = remaining
        pos += 8 + declared + (declared & 1)  # chunks are word-aligned
    return bytes(out)


def synthesize(text: str, voice: Optional[str] = None) -> bytes:
    """Synthesize `text` to speech (WAV bytes) via Groq Orpheus.

    Args:
        text: The text to speak. Truncated to MAX_TTS_CHARS to bound cost.
        voice: Orpheus voice id; defaults to settings.GROQ_ORPHEUS_VOICE.

    Returns:
        WAV audio bytes.

    Raises:
        OrpheusError: on empty input or synthesis failure.

    NOTE: Orpheus requires per-Groq-account model-terms acceptance. Keys whose
    org hasn't accepted the terms return HTTP 400 `model_terms_required`. Since
    the shared Groq key pool mixes accepted + unaccepted keys, we RETRY across
    keys, skipping (and long-cooling) any that report terms-not-accepted, so TTS
    reliably lands on an accepted key instead of failing at random.
    """
    from groq import Groq

    cleaned = (text or "").strip()
    if not cleaned:
        raise OrpheusError("No text to synthesize")

    # Cost guard: cap characters so a single press can't run away.
    if len(cleaned) > settings.MAX_TTS_CHARS:
        cleaned = cleaned[: settings.MAX_TTS_CHARS]

    voice = voice or settings.GROQ_ORPHEUS_VOICE
    tried: set = set()
    last_err: Optional[Exception] = None
    # Try up to (pool size) distinct keys so we can skip terms-unaccepted ones.
    pool_size = len(getattr(_pool, "_keys", []) or []) or 10
    max_attempts = max(1, pool_size)

    for _ in range(max_attempts):
        try:
            api_key = _pool.acquire_key(max_wait=30.0)
        except RuntimeError as e:
            last_err = e
            break
        if api_key in tried:
            continue  # round-robin looped back to a key we already tried
        tried.add(api_key)
        try:
            client = Groq(api_key=api_key)
            resp = client.audio.speech.create(
                model=settings.GROQ_ORPHEUS_MODEL,
                voice=voice,
                input=cleaned,
                response_format="wav",
            )
            if hasattr(resp, "read"):
                data = resp.read()
            elif hasattr(resp, "content"):
                data = resp.content
            else:
                data = bytes(resp)
            if not data:
                raise OrpheusError("Orpheus returned empty audio")
            return _normalize_wav(data)
        except Exception as e:
            last_err = e
            msg = str(e).lower()
            if "model_terms_required" in msg or "terms acceptance" in msg:
                # This Groq org hasn't accepted the Orpheus terms — this key can
                # NEVER do Orpheus until an admin accepts. Long-cool it so the
                # pool skips it, and try the next key.
                logger.warning(f"[Orpheus] key rejected (terms not accepted) — cooling + trying next key")
                _pool.report_429(api_key, cooldown_seconds=3600.0)
                continue
            if "429" in msg or "rate limit" in msg:
                _pool.report_429(api_key)
                continue  # rate-limited — try another key
            # Other errors (network, 5xx) — retry on another key too.
            logger.warning(f"[Orpheus] attempt failed, trying next key: {e}")
            continue

    logger.error(f"[Orpheus] synthesis failed after {len(tried)} key(s): {last_err}")
    raise OrpheusError(f"Speech synthesis failed: {last_err}") from last_err
