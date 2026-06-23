"""Downloader service for video/audio URLs using yt-dlp."""
import logging
import os
import subprocess
from pathlib import Path
from typing import Tuple

from app.services.exceptions import NetworkError

logger = logging.getLogger(__name__)


class Downloader:
    """Service for downloading audio from video URLs using yt-dlp."""

    def __init__(self, output_dir: Path):
        """Initialize the downloader.

        Args:
            output_dir: Directory to save downloaded audio files.
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _cookies_args() -> list:
        """Return ['--cookies', path] if a valid cookies file is configured.

        YouTube blocks datacenter IPs (e.g. AWS) with bot-detection. Supplying
        cookies exported from a logged-in browser makes yt-dlp authenticate as a
        real user and bypasses most of those challenges. Set YTDLP_COOKIES_FILE
        to the path of a Netscape-format cookies.txt. If unset or missing, we
        return [] so behavior is unchanged (no cookies = current behavior).
        """
        cookies_path = os.getenv("YTDLP_COOKIES_FILE", "").strip()
        if cookies_path and os.path.isfile(cookies_path):
            return ["--cookies", cookies_path]
        return []

    @staticmethod
    def _proxy_args() -> list:
        """Return ['--proxy', url] if a proxy is configured.

        YouTube serves media fragments with HTTP 403 to datacenter IPs (AWS/GCP),
        even when cookies + JS-challenge succeed. Routing yt-dlp through a
        residential proxy makes YouTube see a residential IP and serve media
        normally. Set YTDLP_PROXY to e.g. http://user:pass@host:port. If unset,
        returns [] (no proxy = current behavior).
        """
        proxy = os.getenv("YTDLP_PROXY", "").strip()
        if proxy:
            return ["--proxy", proxy]
        return []

    def download_audio_from_url(self, url: str, task_id: str = None) -> Tuple[str, str]:
        """Download audio from URL and extract as WAV file.

        Args:
            url: URL of the video to download.
            task_id: Unique task identifier for unique temp file paths. Falls back to
                a hash of the URL if not provided.

        Returns:
            Tuple of (saved_file_path, video_title).

        Raises:
            NetworkError: If download fails.
        """
        import hashlib
        logger.info(f"Downloading audio from URL: {url}")

        # Unique temp output path per task to avoid collisions between workers
        if task_id is None:
            task_id = hashlib.sha256(url.encode()).hexdigest()[:16]
        temp_output = str(self.output_dir / f"temp_audio_{task_id}")

        # First, get video title for naming
        title = self._get_video_title(url, task_id)

        # Sanitize title for filename
        safe_title = self._sanitize_filename(title)
        output_path = self.output_dir / f"{safe_title}.wav"

        # yt-dlp command to download best audio natively (no extraction)
        # _convert_to_wav will handle the extraction and downsampling safely
        cmd = [
            "yt-dlp",
            "--js-runtimes", "deno:/usr/local/bin/deno",
            "--remote-components", "ejs:github",
            *self._cookies_args(),  # bypass YouTube bot-detection on datacenter IPs
            *self._proxy_args(),  # route via residential proxy to avoid 403 on media
            "--format", "bestaudio/best",
            "--max-filesize", "500M",  # cap download size to prevent disk-fill DoS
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
            # Retry logic for race condition where file exists but isn't fully written
            temp_files = None
            for attempt in range(4):
                exact_match = Path(temp_output)
                if exact_match.exists():
                    temp_files = [exact_match]
                    break
                temp_files = list(self.output_dir.glob(f"temp_audio_{task_id}.*"))
                if temp_files:
                    break
                if attempt < 3:
                    logger.warning(f"Downloaded file not found, retrying in 2s (attempt {attempt + 2}/4)...")
                    import time
                    time.sleep(2)
            if not temp_files:
                raise NetworkError("yt-dlp did not create an output file")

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
            self._cleanup_temp_files(task_id)
            raise NetworkError(f"Download timed out for URL: {url}")
        except subprocess.CalledProcessError as e:
            self._cleanup_temp_files(task_id)
            logger.error(f"yt-dlp error: {e.stderr}")
            raise NetworkError(f"Failed to download video: {e.stderr}")
        except FileNotFoundError:
            self._cleanup_temp_files(task_id)
            raise NetworkError("yt-dlp not found. Please ensure it is installed.")

    def _get_video_title(self, url: str, task_id: str = None) -> str:
        """Get the video title from URL using yt-dlp.

        Args:
            url: URL of the video.
            task_id: Unique task identifier for unique temp file. Falls back to
                a hash of the URL if not provided.

        Returns:
            Video title string.
        """
        import hashlib
        if task_id is None:
            task_id = hashlib.sha256(url.encode()).hexdigest()[:16]
        temp_output = str(self.output_dir / f"temp_title_{task_id}")
        cmd = [
            "yt-dlp",
            "--js-runtimes", "deno:/usr/local/bin/deno",
            "--remote-components", "ejs:github",
            *self._cookies_args(),  # bypass YouTube bot-detection on datacenter IPs
            *self._proxy_args(),  # route via residential proxy to avoid 403 on media
            "--get-title",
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
                timeout=60
            )
            title = result.stdout.strip()
            logger.info(f"Video title: {title}")
            return title if title else "video"
        except subprocess.CalledProcessError:
            return "video"
        finally:
            # Clean up temp file if it exists
            for f in self.output_dir.glob(f"temp_title_{task_id}.*"):
                try:
                    f.unlink()
                except OSError:
                    pass

    def _cleanup_temp_files(self, task_id: str) -> None:
        """Remove any temp files left behind by a failed download.

        Args:
            task_id: Task identifier for temp file names.
        """
        for pattern in [f"temp_audio_{task_id}.*", f"temp_title_{task_id}.*"]:
            for f in self.output_dir.glob(pattern):
                try:
                    f.unlink()
                except OSError:
                    pass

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
