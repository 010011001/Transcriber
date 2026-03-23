"""Whisper API service for local audio transcription."""
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class WhisperTranscriptionError(Exception):
    """Custom exception for Whisper transcription errors."""
    pass


class WhisperService:
    """Service for transcribing audio using local OpenAI Whisper."""

    MODEL_NAME = "base"

    def __init__(self, model: Optional[str] = None):
        """Initialize the Whisper service.

        Args:
            model: Whisper model to use (default: base).
        """
        import whisper
        self.model_name = model or self.MODEL_NAME
        self._model = None

    @property
    def model(self):
        """Lazy load the Whisper model."""
        if self._model is None:
            import whisper
            logger.info(f"Loading Whisper model: {self.model_name}")
            self._model = whisper.load_model(self.model_name)
            logger.info("Whisper model loaded successfully")
        return self._model

    def transcribe_audio(self, audio_path: str) -> str:
        """Transcribe audio file using local Whisper.

        Args:
            audio_path: Path to the audio file (WAV format recommended).

        Returns:
            Transcribed text.

        Raises:
            WhisperTranscriptionError: If transcription fails.
        """
        import torch
        audio_path = Path(audio_path)

        if not audio_path.exists():
            raise WhisperTranscriptionError(f"Audio file not found: {audio_path}")

        # Check for GPU availability (ROCm provides CUDA compatibility layer)
        use_gpu = torch.cuda.is_available()
        use_fp16 = use_gpu

        logger.info(f"Transcribing audio file: {audio_path}")
        logger.info(f"GPU available: {use_gpu}, Using fp16: {use_fp16}")

        if use_gpu:
            logger.info(f"Using GPU: {torch.cuda.get_device_name(0)}")

        try:
            # Transcribe with Whisper
            result = self.model.transcribe(
                str(audio_path),
                language=None,  # Auto-detect language
                fp16=use_fp16,  # Use fp16 for GPU acceleration
                verbose=False,
            )

            transcript = result["text"].strip()
            logger.info(f"Transcription completed. Length: {len(transcript)} characters")

            return transcript

        except Exception as e:
            logger.error(f"Unexpected error during transcription: {e}")
            raise WhisperTranscriptionError(f"Transcription failed: {str(e)}")
