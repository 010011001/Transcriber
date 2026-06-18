"""Local screenshot storage in Hermes's own directory. Never uses R2."""
from pathlib import Path

SCREENSHOT_DIR = Path(__file__).parent / "screenshots"


def save_screenshot(filename: str, data: bytes) -> str:
    """Write image bytes to hermes/screenshots/<filename>; return the filename."""
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    (SCREENSHOT_DIR / filename).write_bytes(data)
    return filename


def read_screenshot(filename: str):
    """Read image bytes back, or None if missing. Used by the worker for Telegram."""
    if not filename:
        return None
    path = SCREENSHOT_DIR / filename
    return path.read_bytes() if path.exists() else None
