"""Downloader service for video/audio URLs using yt-dlp."""
import logging
import os
import subprocess
from pathlib import Path
from typing import Tuple

logger = logging.getLogger(__name__)


class DownloaderError(Exception):
    """Custom exception for downloader errors."""
    pass


class Downloader:
    """Service for downloading audio from video URLs using yt-dlp."""

    def __init__(self, output_dir: Path):
        """Initialize the downloader.

        Args:
            output_dir: Directory to save downloaded audio files.
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def download_audio_from_url(self, url: str) -> Tuple[str, str]:
        """Download audio from URL and extract as WAV file.

        Args:
            url: URL of the video to download.

        Returns:
            Tuple of (saved_file_path, video_title).

        Raises:
            DownloaderError: If download fails.
        """
        logger.info(f"Downloading audio from URL: {url}")

        # Create a temp output path with a placeholder name
        temp_output = str(self.output_dir / "temp_audio")

        # First, get video title for naming
        title = self._get_video_title(url)

        # Sanitize title for filename
        safe_title = self._sanitize_filename(title)
        output_path = self.output_dir / f"{safe_title}.wav"

        # yt-dlp command to download best audio and extract as wav
        cmd = [
            "yt-dlp",
            "--format", "bestaudio/best",
            "--extract-audio",
            "--audio-format", "wav",
            "--audio-quality", "0",
            "--output", temp_output,
            "--no-playlist",
            "--no-color",
            url
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                timeout=600  # 10 minute timeout for download
            )
            logger.info(f"yt-dlp output: {result.stdout}")

            # Find the downloaded file (yt-dlp may have added extension)
            temp_files = list(self.output_dir.glob("temp_audio.*"))
            if not temp_files:
                raise DownloaderError("yt-dlp did not create an output file")

            # Move/rename to final path
            temp_file = temp_files[0]
            final_path = self.output_dir / f"{safe_title}.wav"

            # Convert to proper WAV format (16kHz, mono, 16-bit PCM)
            self._convert_to_wav(str(temp_file), str(final_path))

            # Clean up temp file
            if temp_file.exists():
                os.remove(str(temp_file))

            logger.info(f"Downloaded audio to: {final_path}")
            return str(final_path), title

        except subprocess.TimeoutExpired:
            raise DownloaderError(f"Download timed out for URL: {url}")
        except subprocess.CalledProcessError as e:
            logger.error(f"yt-dlp error: {e.stderr}")
            raise DownloaderError(f"Failed to download video: {e.stderr}")
        except FileNotFoundError:
            raise DownloaderError("yt-dlp not found. Please ensure it is installed.")

    def _get_video_title(self, url: str) -> str:
        """Get the video title from URL using yt-dlp.

        Args:
            url: URL of the video.

        Returns:
            Video title string.
        """
        cmd = [
            "yt-dlp",
            "--get-title",
            "--no-playlist",
            "--no-color",
            url
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                timeout=60
            )
            title = result.stdout.strip()
            logger.info(f"Video title: {title}")
            return title if title else "video"
        except subprocess.CalledProcessError:
            return "video"

    def _sanitize_filename(self, filename: str) -> str:
        """Sanitize filename by removing/replacing invalid characters.

        Args:
            filename: Original filename.

        Returns:
            Sanitized filename safe for filesystem use.
        """
        # Replace spaces with underscores
        filename = filename.replace(" ", "_")
        # Remove or replace special characters
        valid_chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
        filename = "".join(c if c in valid_chars else "_" for c in filename)
        # Collapse multiple underscores
        while "__" in filename:
            filename = filename.replace("__", "_")
        # Limit length
        if len(filename) > 100:
            filename = filename[:100]
        return filename.lower()

    def _convert_to_wav(self, input_path: str, output_path: str) -> None:
        """Convert audio to proper WAV format (16kHz, mono, 16-bit PCM).

        Args:
            input_path: Path to input audio file.
            output_path: Path for output WAV file.
        """
        cmd = [
            "ffmpeg",
            "-i", input_path,
            "-vn",
            "-acodec", "pcm_s16le",
            "-ar", "16000",
            "-ac", "1",
            "-y",
            output_path
        ]

        try:
            subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                timeout=300
            )
        except subprocess.CalledProcessError as e:
            logger.error(f"FFmpeg conversion error: {e.stderr}")
            # If conversion fails, try to just copy the file
            import shutil
            shutil.copy(input_path, output_path)
