"""File service for file system operations."""
import logging
from pathlib import Path
from typing import Dict, Any

logger = logging.getLogger(__name__)


def get_storage_usage(output_path: str = "/app/outputs") -> Dict[str, Any]:
    """Get storage usage statistics for outputs directory.

    Args:
        output_path: Path to outputs directory (default: "/app/outputs")

    Returns:
        Dictionary with storage usage statistics
    """
    output_path = Path(output_path)
    total_bytes = 0
    folder_count = 0
    oldest_folder = None
    newest_folder = None

    try:
        if output_path.exists():
            folders = sorted([d for d in output_path.iterdir() if d.is_dir()])
            folder_count = len(folders)

            for folder in folders:
                # Sum folder sizes
                folder_size = sum(f.stat().st_size for f in folder.rglob('*') if f.is_file())
                total_bytes += folder_size

                if oldest_folder is None:
                    oldest_folder = folder.name
                newest_folder = folder.name

    except Exception as e:
        logger.error(f"Failed to get storage usage: {e}")

    return {
        "total_bytes": total_bytes,
        "folder_count": folder_count,
        "oldest_folder": oldest_folder,
        "newest_folder": newest_folder,
    }