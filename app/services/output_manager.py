"""Output manager service for saving transcription results."""
import logging
import re
from datetime import date
from pathlib import Path
from typing import Tuple

logger = logging.getLogger(__name__)


class OutputManagerError(Exception):
    """Custom exception for output manager errors."""
    pass


class OutputManager:
    """Service for saving transcription outputs to organized folders."""

    def __init__(self, output_dir: Path):
        """Initialize the output manager.

        Args:
            output_dir: Base directory for output files.
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _sanitize_source_name(self, source_name: str) -> str:
        """Sanitize source name for use in folder names.

        Args:
            source_name: Original source name (filename or video title).

        Returns:
            Sanitized source name safe for filesystem use.
        """
        # Convert to lowercase
        sanitized = source_name.lower()
        # Replace spaces with underscores
        sanitized = sanitized.replace(" ", "_")
        # Remove special characters (keep only alphanumeric, dash, underscore)
        sanitized = re.sub(r"[^a-z0-9_-]", "", sanitized)
        # Collapse multiple underscores/dashes
        sanitized = re.sub(r"[_-]+", "_", sanitized)
        # Remove leading/trailing underscores
        sanitized = sanitized.strip("_")
        # Limit length
        if len(sanitized) > 50:
            sanitized = sanitized[:50]
        return sanitized if sanitized else "unnamed"

    def save_outputs(
        self,
        transcript: str,
        summary: str,
        source_name: str
    ) -> Tuple[str, str, str]:
        """Save transcript and summary to organized output folder.

        Args:
            transcript: The transcribed text.
            summary: The generated summary text.
            source_name: Source identifier (filename without extension or video title).

        Returns:
            Tuple of (folder_path, transcript_path, summary_path).

        Raises:
            OutputManagerError: If saving fails.
        """
        # Sanitize source name
        safe_source = self._sanitize_source_name(source_name)

        # Create folder name with date prefix
        today = date.today().isoformat()
        folder_name = f"{today}_{safe_source}"
        folder_path = self.output_dir / folder_name

        # Create folder
        try:
            folder_path.mkdir(parents=True, exist_ok=True)
            logger.info(f"Created output folder: {folder_path}")
        except Exception as e:
            raise OutputManagerError(f"Failed to create output folder: {str(e)}")

        # Write transcript
        transcript_path = folder_path / "transcript.txt"
        try:
            transcript_path.write_text(transcript, encoding="utf-8")
            logger.info(f"Saved transcript to: {transcript_path}")
        except Exception as e:
            raise OutputManagerError(f"Failed to save transcript: {str(e)}")

        # Write summary
        summary_path = folder_path / "summary.txt"
        try:
            summary_path.write_text(summary, encoding="utf-8")
            logger.info(f"Saved summary to: {summary_path}")
        except Exception as e:
            raise OutputManagerError(f"Failed to save summary: {str(e)}")

        return str(folder_path), str(transcript_path), str(summary_path)

    def save_transcript_only(
        self,
        transcript: str,
        source_name: str
    ) -> Tuple[str, str, str]:
        """Save transcript only to organized output folder (no summary).

        Args:
            transcript: The transcribed text.
            source_name: Source identifier (filename without extension or video title).

        Returns:
            Tuple of (folder_path, transcript_path, empty_str).

        Raises:
            OutputManagerError: If saving fails.
        """
        # Sanitize source name
        safe_source = self._sanitize_source_name(source_name)

        # Create folder name with date prefix
        today = date.today().isoformat()
        folder_name = f"{today}_{safe_source}"
        folder_path = self.output_dir / folder_name

        # Create folder
        try:
            folder_path.mkdir(parents=True, exist_ok=True)
            logger.info(f"Created output folder: {folder_path}")
        except Exception as e:
            raise OutputManagerError(f"Failed to create output folder: {str(e)}")

        # Write transcript
        transcript_path = folder_path / "transcript.txt"
        try:
            transcript_path.write_text(transcript, encoding="utf-8")
            logger.info(f"Saved transcript to: {transcript_path}")
        except Exception as e:
            raise OutputManagerError(f"Failed to save transcript: {str(e)}")

        return str(folder_path), str(transcript_path), ""

    def list_outputs(self) -> list:
        """List all output folders.

        Returns:
            List of dicts with folder info (name, date, source).
        """
        outputs = []

        if not self.output_dir.exists():
            return outputs

        for folder in sorted(self.output_dir.iterdir(), reverse=True):
            if folder.is_dir():
                # Parse folder name (format: YYYY-MM-DD_source)
                parts = folder.name.split("_", 1)
                if len(parts) >= 2:
                    folder_date = parts[0]
                    source = parts[1]
                else:
                    folder_date = "unknown"
                    source = folder.name

                outputs.append({
                    "folder_name": folder.name,
                    "date": folder_date,
                    "source": source,
                })

        return outputs
