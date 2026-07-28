"""Audio extraction service using yt-dlp and ffmpeg."""
import logging
import os
import subprocess
from pathlib import Path
from typing import Optional
import asyncio

from app.services.exceptions import ProcessingError

logger = logging.getLogger(__name__)


class AudioExtractor:
    """Service for extracting audio from video files and URLs."""

    # FFmpeg command for converting to WAV (16kHz, mono, 16-bit PCM)
    WAV_CODEC = "pcm_s16le"
    SAMPLE_RATE = "16000"
    CHANNELS = "1"

    def __init__(self, output_dir: Path):
        """Initialize the audio extractor.

        Args:
            output_dir: Directory to save extracted audio files.
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def extract_audio_from_file(self, file_path: str, output_path: str) -> str:
        """Extract audio from a local video/audio file and convert to WAV.

        Args:
            file_path: Path to the local video/audio file.
            output_path: Path where the WAV file should be saved.

        Returns:
            Path to the extracted audio file.

        Raises:
            ProcessingError: If extraction fails.
        """
        file_path = Path(file_path)
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        logger.info(f"Extracting audio from file: {file_path}")

        if not file_path.exists():
            raise ProcessingError(f"File not found: {file_path}")

        # FFmpeg command to extract audio and convert to WAV (16kHz, mono, 16-bit PCM)
        cmd = [
            "ffmpeg",
            "-i", str(file_path),
            "-vn",  # No video
            "-acodec", self.WAV_CODEC,
            "-ar", self.SAMPLE_RATE,
            "-ac", self.CHANNELS,
            "-y",  # Overwrite output file
            str(output_path)
        ]

        try:
            subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                timeout=600  # 10 minute timeout
            )
            logger.info(f"FFmpeg extraction completed for {file_path}")
        except subprocess.TimeoutExpired:
            raise ProcessingError(f"Audio extraction timed out for file: {file_path}")
        except subprocess.CalledProcessError as e:
            logger.error(f"FFmpeg error: {e.stderr}")
            raise ProcessingError(f"Failed to extract audio: {e.stderr}")
        except FileNotFoundError:
            raise ProcessingError("ffmpeg not found. Please ensure it is installed.")

        if not output_path.exists():
            raise ProcessingError(f"Audio file was not created at {output_path}")

        return str(output_path)

    def _ensure_proper_wav_format(self, input_path: str, output_stem: str) -> str:
        """Ensure audio is in proper WAV format (16kHz, mono, 16-bit PCM).

        Args:
            input_path: Path to the input audio file.
            output_stem: Stem (filename without extension) for output.

        Returns:
            Path to the properly formatted WAV file.
        """
        output_path = self.output_dir / f"{output_stem}_converted.wav"

        cmd = [
            "ffmpeg",
            "-i", input_path,
            "-vn",
            "-acodec", self.WAV_CODEC,
            "-ar", self.SAMPLE_RATE,
            "-ac", self.CHANNELS,
            "-y",
            str(output_path)
        ]

        try:
            subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                timeout=300
            )
            # Clean up the original file if conversion was needed
            if input_path != str(output_path):
                os.remove(input_path)
            return str(output_path)
        except subprocess.CalledProcessError as e:
            logger.error(f"Format conversion error: {e.stderr}")
            # If conversion fails, return original file
            return input_path
