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
_PARAMS = urlencode({
    "sample_rate": 16000,
    "encoding": "pcm_s16le",
    "speech_model": settings.ASSEMBLYAI_LIVE_MODEL,
    "speaker_labels": "true",
    "max_speakers": 10,
})
ASSEMBLYAI_RT_URL = f"wss://streaming.assemblyai.com/v3/ws?{_PARAMS}"


class AssemblyAIRealtimeSession:
    """Manages a single real-time transcription session with AssemblyAI v3."""

    def __init__(
        self,
        on_partial: Callable[[str], None],
        on_final: Callable[[str, float, float, Optional[str]], None],
        on_error: Callable[[str], None],
    ):
        self.on_partial = on_partial
        self.on_final = on_final
        self.on_error = on_error
        self._ws = None
        self._running = False
        self._receive_task: Optional[asyncio.Task] = None

    async def connect(self) -> bool:
        """Open connection to AssemblyAI real-time v3 API."""
        try:
            self._ws = await websockets.connect(
                ASSEMBLYAI_RT_URL,
                additional_headers={"Authorization": settings.ASSEMBLYAI_API_KEY},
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
                        utterance = msg.get("utterance", "").strip()
                        words = msg.get("words", [])
                        speaker_label = msg.get("speaker_label") or None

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
                            final_words = [w for w in words if w.get("word_is_final", False)]
                            if not final_words:
                                final_text = utterance if utterance else transcript
                                if final_text:
                                    self.on_final(final_text, audio_start, audio_end, speaker_label)
                            else:
                                current_speaker = None
                                current_chunk = []
                                
                                for w in final_words:
                                    w_speaker = w.get("speaker") or speaker_label
                                    if current_speaker is None:
                                        current_speaker = w_speaker
                                        
                                    if w_speaker != current_speaker:
                                        if current_chunk:
                                            chunk_text = " ".join(cw.get("text", "") for cw in current_chunk).strip()
                                            c_start = current_chunk[0].get("start", 0) / 1000.0
                                            c_end = current_chunk[-1].get("end", 0) / 1000.0
                                            self.on_final(chunk_text, c_start, c_end, current_speaker)
                                        current_chunk = [w]
                                        current_speaker = w_speaker
                                    else:
                                        current_chunk.append(w)
                                        
                                if current_chunk:
                                    chunk_text = " ".join(cw.get("text", "") for cw in current_chunk).strip()
                                    c_start = current_chunk[0].get("start", 0) / 1000.0
                                    c_end = current_chunk[-1].get("end", 0) / 1000.0
                                    self.on_final(chunk_text, c_start, c_end, current_speaker)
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
