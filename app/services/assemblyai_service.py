"""AssemblyAI real-time streaming service (v3 API)."""
import asyncio
import json
import logging
from typing import Callable, Optional
from urllib.parse import urlencode

import websockets

from app.config import settings

logger = logging.getLogger(__name__)

# v3 endpoint with required params
# NOTE: speaker_labels intentionally disabled — live transcript is shown as a
# flat timestamped list. Uploaded-file transcriptions can still use diarization
# via a separate path. Drop `speaker_labels` (and `max_speakers`) to skip
# per-word speaker classification on the wire.
#
# format_turns=true is the ACCURACY/READABILITY win: AssemblyAI returns the
# finalized turn with punctuation, casing, and inverse-text-normalization
# (dates/times/numbers in human form). Default is false → raw, unpunctuated,
# run-on text that reads as "mis-transcribed" even when the words are right.
# With this on we use the server-formatted turn text (see _receive_loop) and
# the downstream sentence splitter can actually break lines on real punctuation.
# Turn-detection tuning (see settings docs). Without these, AssemblyAI uses its
# conversational defaults and a continuous source (a playing video) never closes
# a turn until it's paused — so segments clump and only flush on pause. Lowering
# the silence/confidence thresholds makes turns commit during steady speech.
# These params are Universal-streaming-model only; our active model is
# `universal-streaming-english`, so they apply.
def _build_rt_url(speech_model: Optional[str] = None,
                  conversational: bool = False) -> str:
    """Build the v3 streaming URL.

    speech_model overrides the configured model for a single session (e.g.
    translator sessions in a non-English language need
    `universal-streaming-multilingual` while the default stays English).

    conversational=True swaps the endpointing for the values a two-way
    conversation needs. Transcribing a video wants turns to commit DURING
    steady speech or lines clump; talking to the agent wants the opposite,
    because committing on a 400ms think-pause hands the model half a sentence
    and it answers a fragment. Same API, opposite requirement — so the numbers
    cannot be shared.
    """
    if conversational:
        silence = settings.VOICE_EOT_SILENCE_MS
        confidence = settings.VOICE_EOT_CONFIDENCE
        max_silence = settings.VOICE_MAX_TURN_SILENCE_MS
    else:
        silence = settings.ASSEMBLYAI_MIN_EOT_SILENCE
        confidence = settings.ASSEMBLYAI_EOT_CONFIDENCE
        max_silence = settings.ASSEMBLYAI_MAX_TURN_SILENCE

    params = urlencode({
        "sample_rate": 16000,
        "encoding": "pcm_s16le",
        "speech_model": speech_model or settings.ASSEMBLYAI_LIVE_MODEL,
        "format_turns": "true",
        "max_turn_silence": max_silence,
        "min_end_of_turn_silence_when_confident": silence,
        "end_of_turn_confidence_threshold": confidence,
    })
    return f"wss://streaming.assemblyai.com/v3/ws?{params}"


ASSEMBLYAI_RT_URL = _build_rt_url()


class AssemblyAIRealtimeSession:
    """Manages a single real-time transcription session with AssemblyAI v3."""

    def __init__(
        self,
        on_partial: Callable[[str], None],
        on_final: Callable[[str, float, float], None],
        on_error: Callable[[str], None],
        api_key: Optional[str] = None,
        speech_model: Optional[str] = None,
        conversational: bool = False,
    ):
        self.on_partial = on_partial
        self.on_final = on_final
        self.on_error = on_error
        # When a pooled key is supplied use it; otherwise fall back to the
        # single legacy setting (backward compatible).
        self._api_key = api_key or settings.ASSEMBLYAI_API_KEY
        # Per-session URL — default model and transcription endpointing unless
        # the caller overrides either.
        self._url = (_build_rt_url(speech_model, conversational)
                     if (speech_model or conversational) else ASSEMBLYAI_RT_URL)
        self._ws = None
        self._running = False
        self._receive_task: Optional[asyncio.Task] = None
        # Mirrors the format_turns wire param. When True the receive loop waits
        # for the FORMATTED (punctuated) turn and skips the raw duplicate.
        self._format_turns = "format_turns=true" in self._url

    async def connect(self) -> bool:
        """Open connection to AssemblyAI real-time v3 API."""
        try:
            self._ws = await websockets.connect(
                self._url,
                additional_headers={"Authorization": self._api_key},
                ping_interval=5,
                ping_timeout=20,
            )

            # Wait for session_begins
            raw = await asyncio.wait_for(self._ws.recv(), timeout=10)
            msg = json.loads(raw)

            msg_type = msg.get("type") or msg.get("message_type", "")
            if msg_type not in ("SessionBegins", "session_begins", "Begin"):
                # Some versions just send session info directly — check for session_id
                if not msg.get("session_id"):
                    logger.error(f"[AssemblyAI] Unexpected first message: {msg}")
                    return False

            self._running = True
            logger.info(f"[AssemblyAI] Session begun: {msg.get('session_id', 'unknown')}")

            self._receive_task = asyncio.create_task(self._receive_loop())
            return True

        except Exception as e:
            logger.error(f"[AssemblyAI] Connect error: {e}")
            self.on_error(f"Failed to connect to transcription service: {e}")
            return False

    async def send_audio(self, pcm_bytes: bytes) -> None:
        """Send raw PCM16 audio bytes to AssemblyAI."""
        if not self._ws or not self._running:
            return
        try:
            await self._ws.send(pcm_bytes)
        except Exception as e:
            logger.warning(f"[AssemblyAI] Send audio error: {e}")

    async def terminate(self) -> None:
        """Gracefully terminate the session."""
        self._running = False
        if self._ws:
            try:
                await self._ws.send(json.dumps({"type": "Terminate"}))
                await asyncio.sleep(0.5)
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        if self._receive_task and not self._receive_task.done():
            self._receive_task.cancel()
            try:
                await self._receive_task
            except asyncio.CancelledError:
                pass

    async def _receive_loop(self) -> None:
        """Background task: receive and dispatch AssemblyAI v3 Turn messages."""
        try:
            async for raw in self._ws:
                if not self._running:
                    break
                try:
                    msg = json.loads(raw)
                    msg_type = msg.get("type") or msg.get("message_type", "")

                    if msg_type == "Turn":
                        transcript = msg.get("transcript", "").strip()
                        end_of_turn = msg.get("end_of_turn", False)
                        # v3 + format_turns: end-of-turn fires TWICE — first the
                        # raw turn (turn_is_formatted=false), then the polished
                        # one with punctuation/casing (turn_is_formatted=true).
                        is_formatted = bool(msg.get("turn_is_formatted", False))
                        utterance = msg.get("utterance", "").strip()
                        words = msg.get("words", [])

                        # Get audio start from first word (ms → seconds)
                        audio_start = 0.0
                        if words:
                            audio_start = words[0].get("start", 0) / 1000.0

                        # Get audio end from last final word
                        audio_end = audio_start
                        final_words = [w for w in words if w.get("word_is_final", False)]
                        if final_words:
                            audio_end = final_words[-1].get("end", 0) / 1000.0

                        if end_of_turn:
                            # With format_turns on, wait for the FORMATTED turn so
                            # the committed text has punctuation/casing — that is
                            # what lets the downstream splitter put each sentence
                            # on its own line. Skip the raw (unformatted) duplicate
                            # to avoid emitting every utterance twice.
                            if self._format_turns and not is_formatted:
                                # Still surface the raw text as an interim so the UI
                                # isn't blank while the formatted version arrives.
                                if transcript:
                                    self.on_partial(transcript)
                            else:
                                # Prefer the server-formatted turn transcript; fall
                                # back to utterance, then a raw word-join only if
                                # nothing better exists.
                                final_text = transcript or utterance
                                if not final_text and final_words:
                                    final_text = " ".join(
                                        cw.get("text", "") for cw in final_words
                                    ).strip()
                                if final_text:
                                    self.on_final(final_text, audio_start, audio_end)
                        else:
                            if transcript:
                                self.on_partial(transcript)

                    elif msg_type in ("SessionTerminated", "session_terminated"):
                        logger.info("[AssemblyAI] Session terminated by server")
                        break

                    elif "error" in msg:
                        err = msg.get("error", str(msg))
                        logger.error(f"[AssemblyAI] Error: {err}")
                        self.on_error(err)

                except json.JSONDecodeError:
                    pass
                except Exception as e:
                    logger.warning(f"[AssemblyAI] Receive loop error: {e}")

        except websockets.exceptions.ConnectionClosed as e:
            logger.info(f"[AssemblyAI] Connection closed: {e}")
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error(f"[AssemblyAI] Receive loop fatal: {e}")
            if self._running:
                self.on_error(f"Transcription connection lost: {e}")
        finally:
            self._running = False
