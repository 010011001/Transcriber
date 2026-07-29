"""Groq cloud Whisper API service for audio transcription.

Uses GroqKeyPool for round-robin key rotation with automatic 429 failover.
"""
import logging
import re
import time
from pathlib import Path
from typing import Optional, List, Dict

from app.services.exceptions import ProcessingError
from app.services.groq_key_pool import GroqKeyPool

logger = logging.getLogger(__name__)

# Prompt used on retry when first pass returns empty/near-empty results (music, singing, etc.)
MUSIC_LYRICS_PROMPT = (
    "Transcribe the sung lyrics and any spoken words in this audio. "
    "Include all vocals even if mixed with background music or instruments."
)

# Whisper hallucinations on near-silent audio — filter these out
# before returning results to callers.
HALLUCINATION_PHRASES = {
    "thank you",
    "thanks for watching",
    "thanks for watching!",
    "thank you for watching",
    "thank you for watching!",
    "thank you.",
    "thanks.",
    "gracias",
    "gracias.",
    "obrigado",
    "obrigado.",
    "merci",
    "merci.",
    "danke",
    "danke.",
    "arigato",
    "bye",
    "bye.",
    "bye bye",
    "bye bye.",
    "...",
    "[ silence ]",
    "[silence]",
    "[ blank_audio ]",
    "[blank_audio]",
}

# Substring / multilingual patterns (YouTube-style outros on quiet chunks)
HALLUCINATION_SUBSTRINGS = (
    "subscribe",
    "subscrib",  # common partial
    "thanks for watching",
    "thank you for watching",
    "like and subscribe",
    "hit the bell",
    "перегляд",  # e.g. дякую за перегляд
    "ご視聴",
    "視聴ありがとう",
    "gracias por ver",
    "merci d'avoir",
    "obrigado por assistir",
)


def is_hallucination(text: str) -> bool:
    """Return True if text matches known Whisper hallucination patterns."""
    t = text.strip()
    if not t:
        return True

    lower = t.lower()
    if lower in HALLUCINATION_PHRASES:
        return True

    for phrase in HALLUCINATION_SUBSTRINGS:
        if phrase in lower:
            return True

    # Emoji-heavy or symbol-only lines (e.g. 💬Subscribe🐻)
    letters = sum(1 for c in t if c.isalpha())
    if len(t) >= 3 and letters / len(t) < 0.25:
        return True

    # Subscribe CTAs with little prose
    if re.search(r"subscribe", lower) and letters < 40:
        return True

    return False


class GroqWhisperService:
    """Service for transcribing audio using Groq's cloud Whisper API.

    Fully offloads speech-to-text to Groq's LPU cloud infrastructure —
    no local GPU required.  Uses the shared GroqKeyPool for key rotation.
    """

    MODEL = "whisper-large-v3"

    def __init__(self, api_key: Optional[str] = None):
        """Initialize the Groq Whisper service.

        Args:
            api_key: Ignored (kept for backward compat). Pool manages keys.
        """
        self._pool = GroqKeyPool()
        # Language Whisper detected on the most recent call (lowercase, as the
        # API reports it — e.g. "english", "chinese"). Empty until the first
        # transcription. See the note where it is set.
        self.last_detected_language = ""

    def transcribe_audio(
        self,
        audio_path: str,
        time_offset: float = 0.0,
        context_prompt: Optional[str] = None,
        skip_lyrics_retry: bool = False,
        language: Optional[str] = None,
    ) -> List[Dict]:
        """Transcribe audio file using Groq's cloud Whisper API (verbose_json).

        Returns timed segments so callers can build a timeline across chunks.
        Uses a two-pass approach: if the first pass returns empty/near-empty
        results (common with music), retries with a lyrics-focused prompt.

        Args:
            audio_path: Path to the audio file.
            time_offset: Seconds to add to each segment's start/end times.
                         Used when stitching chunks of a longer recording.
            language: Optional ISO-639-1 code (e.g. "tl", "es") to force the
                      transcription language. None = Whisper auto-detects. Used by
                      the Live Translator to lock STT to the user's chosen source
                      language (incl. ones AssemblyAI can't do, like Tagalog).

        Returns:
            List of segment dicts: [{"start": float, "end": float, "text": str}, ...]

        Raises:
            ProcessingError: If transcription fails.
        """
        # First pass: use context from previous chunk if available
        segments = self._call_whisper(audio_path, time_offset, prompt=context_prompt, language=language)

        if segments or skip_lyrics_retry:
            return segments

        # Second pass: retry with music/lyrics prompt (batch/music only; not live)
        logger.info(
            f"First pass returned empty for {Path(audio_path).name}. "
            f"Retrying with lyrics prompt..."
        )
        segments = self._call_whisper(audio_path, time_offset, prompt=MUSIC_LYRICS_PROMPT, language=language)

        if segments:
            logger.info(f"Lyrics prompt recovered {len(segments)} segments")
        else:
            logger.warning(f"Both passes returned empty for {Path(audio_path).name}")

        return segments

    def _call_whisper(
        self,
        audio_path: str,
        time_offset: float = 0.0,
        prompt: Optional[str] = None,
        language: Optional[str] = None,
    ) -> List[Dict]:
        """Call Groq Whisper API with retry logic.

        Args:
            audio_path: Path to the audio file.
            time_offset: Seconds to add to each segment's timestamps.
            prompt: Optional prompt to guide Whisper (e.g. for music/lyrics).
            language: Optional ISO-639-1 code to force the language (None = auto-detect).

        Returns:
            List of segment dicts.

        Raises:
            ProcessingError: If transcription fails after all retries.
        """
        from groq import Groq

        audio_path = Path(audio_path)
        if not audio_path.exists():
            raise ProcessingError(f"Audio file not found: {audio_path}")

        pass_label = "with prompt" if prompt else "standard"
        logger.info(f"Transcribing via Groq Whisper ({pass_label}): {audio_path.name}")

        max_retries = 5
        base_delay = 2.0

        for attempt in range(max_retries):
            api_key = None
            try:
                api_key = self._pool.acquire_key()
                client = Groq(api_key=api_key)

                # Build API call kwargs
                create_kwargs: Dict = {
                    "file": (audio_path.name, open(audio_path, "rb").read()),
                    "model": self.MODEL,
                    "response_format": "verbose_json",
                    "timestamp_granularities": ["segment"],
                    # Forced language (ISO code) when provided; else auto-detect.
                    "language": language,
                }
                if prompt:
                    create_kwargs["prompt"] = prompt

                response = client.audio.transcriptions.create(**create_kwargs)

                # What language Whisper actually HEARD. Only meaningful when we
                # let it auto-detect (forcing `language` makes it echo the force
                # back). The Live Translator reads this to tell "the speaker is
                # talking in the target language" from "this needs translating",
                # so English speech in a Chinese->English session isn't sent
                # through the translator to come back as itself.
                self.last_detected_language = str(
                    getattr(response, "language", "") or ""
                ).strip().lower()

                # response is an object with .segments (list of segment objects)
                segments: List[Dict] = []
                raw_segments = getattr(response, "segments", None) or []
                for seg in raw_segments:
                    # seg may be a dict or an object with attributes
                    if isinstance(seg, dict):
                        start = float(seg.get("start", 0))
                        end = float(seg.get("end", 0))
                        text = str(seg.get("text", "")).strip()
                    else:
                        start = float(getattr(seg, "start", 0))
                        end = float(getattr(seg, "end", 0))
                        text = str(getattr(seg, "text", "")).strip()

                    if text and not is_hallucination(text):
                        segments.append({
                            "start": round(start + time_offset, 2),
                            "end": round(end + time_offset, 2),
                            "text": text,
                        })
                    elif text and is_hallucination(text):
                        logger.info(
                            f"Filtered hallucination: '{text}' "
                            f"in {Path(audio_path).name}"
                        )

                logger.info(
                    f"Groq transcription complete ({pass_label}). "
                    f"Segments: {len(segments)}, offset: {time_offset}s"
                )
                return segments

            except Exception as e:
                error_str = str(e).lower()
                is_rate_limit = any(kw in error_str for kw in ["429", "rate limit", "too many requests"])
                is_transient = any(kw in error_str for kw in ["server error", "timeout", "temporarily", "503", "502"])

                if is_rate_limit and api_key:
                    self._pool.report_429(api_key)
                    logger.warning(
                        f"Groq 429 on attempt {attempt + 1}/{max_retries}: "
                        f"key marked cooling, retrying with next key..."
                    )
                    continue

                if is_transient and attempt < max_retries - 1:
                    delay = base_delay * (2 ** attempt)
                    logger.warning(f"Groq API error on attempt {attempt + 1}/{max_retries}: {e}. Retrying in {delay}s...")
                    time.sleep(delay)
                    continue

                logger.error(f"Groq transcription error: {e}")
                raise ProcessingError(f"Groq transcription failed: {str(e)}")

        raise ProcessingError("Groq transcription failed after all retries")
