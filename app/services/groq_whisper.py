"""Groq cloud Whisper API service for audio transcription.

Uses GroqKeyPool for round-robin key rotation with automatic 429 failover.
"""
import logging
import time
from pathlib import Path
from typing import Optional

from app.services.exceptions import ProcessingError
from app.services.groq_key_pool import GroqKeyPool

logger = logging.getLogger(__name__)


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

    def transcribe_audio(self, audio_path: str) -> str:
        """Transcribe audio file using Groq's cloud Whisper API.

        Acquires a key from the pool, calls Groq, and on 429 marks the key
        as cooling and retries with another key.

        Args:
            audio_path: Path to the audio file.

        Returns:
            Transcribed text.

        Raises:
            ProcessingError: If transcription fails.
        """
        from groq import Groq

        audio_path = Path(audio_path)
        if not audio_path.exists():
            raise ProcessingError(f"Audio file not found: {audio_path}")

        logger.info(f"Transcribing via Groq cloud Whisper: {audio_path.name}")

        max_retries = 5
        base_delay = 2.0

        for attempt in range(max_retries):
            api_key = None
            try:
                api_key = self._pool.acquire_key()
                client = Groq(api_key=api_key)

                with open(audio_path, "rb") as audio_file:
                    response = client.audio.transcriptions.create(
                        file=(audio_path.name, audio_file.read()),
                        model=self.MODEL,
                        response_format="text",
                        language=None,  # Auto-detect language
                    )

                # response is a plain string when response_format="text"
                transcript = response.strip() if isinstance(response, str) else response.text.strip()
                logger.info(f"Groq transcription complete. Length: {len(transcript)} characters")
                return transcript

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
                    # Immediate retry with next key — no sleep needed
                    continue

                if is_transient and attempt < max_retries - 1:
                    delay = base_delay * (2 ** attempt)
                    logger.warning(f"Groq API error on attempt {attempt + 1}/{max_retries}: {e}. Retrying in {delay}s...")
                    time.sleep(delay)
                    continue

                logger.error(f"Groq transcription error: {e}")
                raise ProcessingError(f"Groq transcription failed: {str(e)}")

        raise ProcessingError("Groq transcription failed after all retries")
