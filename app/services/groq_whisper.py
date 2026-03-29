"""Groq cloud Whisper API service for audio transcription."""
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class GroqWhisperError(Exception):
    """Custom exception for Groq Whisper transcription errors."""
    pass


class GroqWhisperService:
    """Service for transcribing audio using Groq's cloud Whisper API.

    Fully offloads speech-to-text to Groq's LPU cloud infrastructure —
    no local GPU required.
    """

    MODEL = "whisper-large-v3"

    def __init__(self, api_key: Optional[str] = None):
        """Initialize the Groq Whisper service.

        Args:
            api_key: Groq API key. Defaults to GROQ_API_KEY env var.
        """
        self.api_key = api_key or os.getenv("GROQ_API_KEY")
        if not self.api_key:
            raise GroqWhisperError(
                "GROQ_API_KEY is not set. Add it to your .env file."
            )

    def transcribe_audio(self, audio_path: str) -> str:
        """Transcribe audio file using Groq's cloud Whisper API.

        Args:
            audio_path: Path to the audio file.

        Returns:
            Transcribed text.

        Raises:
            GroqWhisperError: If transcription fails.
        """
        from groq import Groq

        audio_path = Path(audio_path)
        if not audio_path.exists():
            raise GroqWhisperError(f"Audio file not found: {audio_path}")

        logger.info(f"Transcribing via Groq cloud Whisper: {audio_path.name}")

        try:
            client = Groq(api_key=self.api_key)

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
            logger.error(f"Groq transcription error: {e}")
            raise GroqWhisperError(f"Groq transcription failed: {str(e)}")
