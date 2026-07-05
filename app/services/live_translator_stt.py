"""Chunked Whisper STT for the Live Translator (Feature 1 language fix).

AssemblyAI streaming can't transcribe many languages (e.g. Tagalog). Groq
Whisper (`whisper-large-v3`) supports ~99 languages but is a FILE API, not a
stream. This helper bridges the gap: it buffers incoming PCM16 (16kHz mono)
frames and, on a flush trigger (enough audio buffered, or a longer idle gap),
wraps the buffer into a WAV and transcribes it via Groq Whisper — giving a
near-live, "chunked pseudo-streaming" transcript.

Used ONLY by the `translator` live mode. All other live modes stay on
AssemblyAI. Trade-off: ~chunk-length latency (a few seconds) vs AAI's sub-second.
"""
import logging
import os
import tempfile
import time
import wave
from typing import Optional

logger = logging.getLogger(__name__)

# PCM assumptions (must match the client worklet output + AAI path): 16kHz mono
# signed 16-bit little-endian.
SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2          # bytes per sample (16-bit)
CHANNELS = 1
_BYTES_PER_SEC = SAMPLE_RATE * SAMPLE_WIDTH * CHANNELS  # 32000

# Flush when we've buffered at least this many seconds of audio.
DEFAULT_CHUNK_SECONDS = 4.0
# Also flush a smaller buffer if we've been idle (no new audio) this long, so a
# short final utterance isn't stranded in the buffer.
IDLE_FLUSH_SECONDS = 1.5
# Don't bother transcribing buffers shorter than this (avoids empty/noise calls).
MIN_FLUSH_SECONDS = 0.6


class LiveTranslatorSTT:
    """Per-session PCM buffer that transcribes in chunks via Groq Whisper.

    Not thread-safe by design — driven from a single WebSocket receive loop.
    """

    def __init__(
        self,
        language_code: Optional[str] = None,
        chunk_seconds: float = DEFAULT_CHUNK_SECONDS,
        overlap_seconds: float = 0.0,
    ):
        # ISO-639-1 code for Whisper's `language=` (e.g. "tl", "es"). None = auto-detect.
        self._language = (language_code or "").strip() or None
        self._chunk_bytes = int(chunk_seconds * _BYTES_PER_SEC)
        # Tail of each flushed chunk re-fed into the next one so a word split
        # across the boundary isn't clipped. Kept sample-aligned (16-bit).
        self._overlap_bytes = (int(overlap_seconds * _BYTES_PER_SEC) // SAMPLE_WIDTH) * SAMPLE_WIDTH
        self._buf = bytearray()
        self._last_add = time.time()
        # Lazily created so tests can patch the service.
        self._whisper = None

    # ── buffering ────────────────────────────────────────────────────
    def add_audio(self, pcm: bytes) -> None:
        if pcm:
            self._buf.extend(pcm)
            self._last_add = time.time()

    def should_flush(self) -> bool:
        """True when the buffer is big enough, or a short buffer has gone idle."""
        if len(self._buf) >= self._chunk_bytes:
            return True
        if (
            len(self._buf) >= int(MIN_FLUSH_SECONDS * _BYTES_PER_SEC)
            and (time.time() - self._last_add) >= IDLE_FLUSH_SECONDS
        ):
            return True
        return False

    def has_pending(self) -> bool:
        return len(self._buf) >= int(MIN_FLUSH_SECONDS * _BYTES_PER_SEC)

    # ── transcription ────────────────────────────────────────────────
    def flush(self) -> str:
        """Transcribe the buffered audio and clear it. Returns text ("" on failure/empty).

        NEVER raises — a transcription failure must not break the live session.
        """
        if len(self._buf) < int(MIN_FLUSH_SECONDS * _BYTES_PER_SEC):
            return ""
        pcm = bytes(self._buf)
        self._buf.clear()
        if self._overlap_bytes and len(pcm) > self._overlap_bytes:
            # Retain the tail; it's shorter than MIN_FLUSH_SECONDS so it never
            # re-flushes on its own — it only prefixes the next chunk.
            self._buf.extend(pcm[-self._overlap_bytes:])
        return self._transcribe(pcm)

    def _transcribe(self, pcm: bytes) -> str:
        tmp_path = None
        try:
            fd, tmp_path = tempfile.mkstemp(suffix=".wav", prefix="livetrans_")
            os.close(fd)
            with wave.open(tmp_path, "wb") as wf:
                wf.setnchannels(CHANNELS)
                wf.setsampwidth(SAMPLE_WIDTH)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(pcm)

            if self._whisper is None:
                from app.services.groq_whisper import GroqWhisperService
                self._whisper = GroqWhisperService()

            segments = self._whisper.transcribe_audio(
                tmp_path, skip_lyrics_retry=True, language=self._language
            )
            return " ".join(s.get("text", "") for s in segments).strip()
        except Exception as e:  # noqa: BLE001 — never propagate into the session
            logger.warning(f"[LiveTranslatorSTT] chunk transcription failed (swallowed): {e}")
            return ""
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
