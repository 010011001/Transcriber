"""VAD-endpointed Groq Whisper STT for the Voice AI agent.

A drop-in replacement for `AssemblyAIRealtimeSession`: same constructor
callbacks and the same `connect()` / `send_audio()` / `terminate()` surface,
so `voice_agent.py` can swap engines without knowing which one it holds.

WHY THIS EXISTS — cost. AssemblyAI streaming bills the whole session
wall-clock: you pay while the caller is silent and while your own agent is
talking. Groq Whisper is a file API and bills only the audio you actually
send, which for a turn-based agent is roughly the fraction of the call the
user is speaking. At the measured rates (AAI £0.15/hr = $0.003335/min vs
Whisper $0.04/hr = $0.000667/min) this is the difference between Voice AI
running at -53% margin and running at break-even.

WHAT ASSEMBLYAI WAS ALSO DOING FOR US — end-of-turn detection. Its FINAL turn
event is what drives the strict turn-taking lock in voice_agent.py, so
replacing the transcriber means replacing the endpointer too. That is what the
VAD here is for: a turn ends when the speaker has paused for
VOICE_VAD_ENDPOINT_MS, at which point the whole utterance goes to Whisper in
one call and comes back as `on_final`.

⚠️ NO PARTIALS. Whisper cannot stream, so `on_partial` is never invoked and
the UI shows no live text while the user speaks — only the finalised turn.
Emitting partials would mean transcribing the buffer repeatedly mid-utterance,
which multiplies the per-turn cost and defeats the reason for the swap.

Accuracy note: the model defaults to `whisper-large-v3`, NOT `-turbo`.
Benchmarked on 120 LibriSpeech test-clean utterances (turn-length, exact human
transcripts): large-v3 97.89%, turbo 97.46%. Turbo's errors skew toward
dropping whole clauses, which in a voice agent means confidently answering a
question the caller did not ask — a worse failure than a misheard word.
"""
import asyncio
import logging
import os
import tempfile
import time
import wave
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# Must match the browser worklet output and the AAI path: 16kHz mono s16le.
SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2
CHANNELS = 1
_BYTES_PER_SEC = SAMPLE_RATE * SAMPLE_WIDTH * CHANNELS

_VAD_FRAME_MS = 30
_VAD_FRAME_BYTES = SAMPLE_RATE * SAMPLE_WIDTH * _VAD_FRAME_MS // 1000  # 960

# ── Tunables ──────────────────────────────────────────────────────────
# Pause that ends a turn. Deliberately LONGER than the Live Translator's
# 500ms: the translator only has to cut a chunk (a wrong cut costs a seam),
# whereas here a premature cut interrupts the caller mid-thought and the agent
# replies to half a sentence. AssemblyAI's own range is 400-2400ms.
VAD_ENDPOINT_MS = int(os.getenv("VOICE_VAD_ENDPOINT_MS", "700"))
VAD_AGGRESSIVENESS = int(os.getenv("VOICE_VAD_AGGRESSIVENESS", "2"))
# Safety valve for a caller who never pauses. Not a quality knob — a turn
# should almost always end on the pause above.
MAX_UTTERANCE_SECONDS = float(os.getenv("VOICE_MAX_UTTERANCE_SECONDS", "30"))
# Utterances shorter than this are discarded as coughs/clicks rather than sent
# to Whisper, whose documented failure mode on near-silence is inventing text.
MIN_SPEECH_MS = int(os.getenv("VOICE_MIN_SPEECH_MS", "300"))
WHISPER_MODEL = os.getenv("VOICE_WHISPER_MODEL", "whisper-large-v3")


class _VoiceDetector:
    """webrtcvad with a mean-amplitude fallback, so a missing native wheel
    degrades to energy gating instead of killing voice sessions."""

    _ENERGY_THRESHOLD = 130

    def __init__(self, aggressiveness: int = VAD_AGGRESSIVENESS):
        self._vad = None
        try:
            import webrtcvad
            self._vad = webrtcvad.Vad(aggressiveness)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[VoiceWhisperSTT] webrtcvad unavailable ({e}); energy fallback")

    def is_speech(self, frame: bytes) -> bool:
        if self._vad is not None:
            try:
                return self._vad.is_speech(frame, SAMPLE_RATE)
            except Exception:  # noqa: BLE001 — malformed frame: fail open
                return True
        import array
        samples = array.array("h", frame)
        if not samples:
            return False
        return (sum(abs(s) for s in samples) / len(samples)) >= self._ENERGY_THRESHOLD


class VoiceAgentWhisperSTT:
    """Turn-shaped Whisper STT driven by VAD endpointing.

    Not thread-safe by design — driven from a single WebSocket receive loop,
    exactly like the AssemblyAI session it replaces.
    """

    def __init__(
        self,
        on_partial: Callable[[str], None],
        on_final: Callable[[str, float, float], None],
        on_error: Callable[[str], None],
        api_key: Optional[str] = None,        # accepted + ignored (pool owns keys)
        speech_model: Optional[str] = None,
        language: Optional[str] = "en",
    ):
        self.on_partial = on_partial
        self.on_final = on_final
        self.on_error = on_error
        # Voice AI is English-only anyway — Orpheus TTS only speaks English —
        # so locking the language is safe here in a way it is NOT for the
        # translator, where a forced language makes Whisper TRANSLATE
        # mismatched speech instead of transcribing it.
        self._language = language
        self._model = speech_model or WHISPER_MODEL

        self._buf = bytearray()          # current utterance
        self._vad_carry = bytearray()    # partial VAD frame
        self._vad = _VoiceDetector()
        self._speech_ms = 0              # speech detected in this utterance
        self._silence_ms = 0             # trailing silence since last speech
        self._seen_speech = False
        self._stream_pos = 0.0           # seconds of audio consumed overall
        self._utt_start = 0.0            # stream position where this utterance began
        self._running = False
        self._whisper = None
        self._inflight: Optional[asyncio.Task] = None

    # ── lifecycle (mirrors AssemblyAIRealtimeSession) ─────────────────
    async def connect(self) -> bool:
        """No socket to open — Whisper is a request/response API."""
        self._running = True
        logger.info(
            "[VoiceWhisperSTT] engine ready (model=%s endpoint=%dms agg=%d)",
            self._model, VAD_ENDPOINT_MS, VAD_AGGRESSIVENESS,
        )
        return True

    async def send_audio(self, pcm_bytes: bytes) -> None:
        if not self._running or not pcm_bytes:
            return
        self._buf.extend(pcm_bytes)
        self._stream_pos += len(pcm_bytes) / float(_BYTES_PER_SEC)

        # Classify complete VAD frames; keep the remainder for next time.
        self._vad_carry.extend(pcm_bytes)
        while len(self._vad_carry) >= _VAD_FRAME_BYTES:
            frame = bytes(self._vad_carry[:_VAD_FRAME_BYTES])
            del self._vad_carry[:_VAD_FRAME_BYTES]
            if self._vad.is_speech(frame):
                if not self._seen_speech:
                    # Utterance begins at the first speech frame, not at the
                    # first byte — otherwise leading silence inflates the
                    # reported turn start.
                    self._utt_start = max(0.0, self._stream_pos - (len(self._buf) / float(_BYTES_PER_SEC)))
                self._seen_speech = True
                self._speech_ms += _VAD_FRAME_MS
                self._silence_ms = 0
            elif self._seen_speech:
                self._silence_ms += _VAD_FRAME_MS

        if self._should_endpoint():
            self._cut_turn()

    def _should_endpoint(self) -> bool:
        if not self._seen_speech:
            # Never accumulate pure silence: drop all but a small tail so a
            # caller who leaves the mic open does not grow the buffer forever.
            if len(self._buf) > _BYTES_PER_SEC:
                del self._buf[:-_BYTES_PER_SEC // 2]
            return False
        if self._silence_ms >= VAD_ENDPOINT_MS:
            return True
        return len(self._buf) / float(_BYTES_PER_SEC) >= MAX_UTTERANCE_SECONDS

    def _cut_turn(self) -> None:
        """Hand the finished utterance to Whisper WITHOUT blocking the socket."""
        pcm = bytes(self._buf)
        speech_ms = self._speech_ms
        start, end = self._utt_start, self._stream_pos

        self._buf = bytearray()
        self._vad_carry = bytearray()
        self._speech_ms = 0
        self._silence_ms = 0
        self._seen_speech = False

        if speech_ms < MIN_SPEECH_MS:
            logger.debug("[VoiceWhisperSTT] dropped %dms blip", speech_ms)
            return

        prev = self._inflight
        self._inflight = asyncio.create_task(self._transcribe_and_emit(pcm, start, end, prev))

    async def _transcribe_and_emit(self, pcm, start, end, prev) -> None:
        # Serialise turns: a caller who talks over the tail of the previous
        # utterance must not have their turns delivered out of order.
        if prev is not None and not prev.done():
            try:
                await prev
            except Exception:  # noqa: BLE001
                pass
        try:
            text = await asyncio.to_thread(self._transcribe, pcm)
        except Exception as e:  # noqa: BLE001 — never kill the session
            logger.warning(f"[VoiceWhisperSTT] transcription failed: {e}")
            return
        # Strip explicitly rather than trusting _transcribe: a whitespace-only
        # result is truthy, and firing it would hand the agent an empty turn.
        text = (text or "").strip()
        if text:
            try:
                self.on_final(text, start, end)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"[VoiceWhisperSTT] on_final raised: {e}")

    def _transcribe(self, pcm: bytes) -> str:
        tmp_path = None
        try:
            fd, tmp_path = tempfile.mkstemp(suffix=".wav", prefix="voicestt_")
            os.close(fd)
            with wave.open(tmp_path, "wb") as wf:
                wf.setnchannels(CHANNELS)
                wf.setsampwidth(SAMPLE_WIDTH)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(pcm)

            if self._whisper is None:
                from app.services.groq_whisper import GroqWhisperService
                self._whisper = GroqWhisperService()
                self._whisper.MODEL = self._model

            segments = self._whisper.transcribe_audio(
                tmp_path,
                skip_lyrics_retry=True,
                language=self._language,
            )
            return " ".join(s.get("text", "") for s in segments).strip()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[VoiceWhisperSTT] chunk failed (swallowed): {e}")
            return ""
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    async def terminate(self) -> None:
        """Flush a turn still in the buffer, then wait for work in flight.

        drain_final_turn() feeds ~1.2s of silence before calling this, which
        normally endpoints the last utterance on its own. This is the backstop
        for a caller whose final words arrive with no trailing silence at all.
        """
        self._running = False
        if self._seen_speech and self._speech_ms >= MIN_SPEECH_MS:
            self._cut_turn()
        if self._inflight is not None and not self._inflight.done():
            try:
                await asyncio.wait_for(asyncio.shield(self._inflight), timeout=10.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                logger.info("[VoiceWhisperSTT] final turn still in flight at close")
            except Exception:  # noqa: BLE001
                pass
