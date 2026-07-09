"""Voice Agent WebSocket route (Feature 3).

Self-built real-time loop, parallel to /ws/live but NOT the AssemblyAI
Voice Agent product:

    browser mic (PCM16) --WS--> /ws/voice-agent
      --> AssemblyAI streaming STT  (the ear)
      --> Ollama gpt-oss reply, shaped by a 'voice' profile persona  (the brain)
      --> Groq Orpheus TTS, English  (the voice)  --> back to browser as base64 WAV

Turn-taking is STRICT (hard lock, 2026-07-09): AssemblyAI end-of-turn
(on_final) triggers one reply per user turn, and while the agent is
replying the mic is muted server-side — browser audio is discarded and
STT partials/finals are dropped. No barge-in/interruption (accepted
tradeoff). The browser is told whose turn it is via `turn_state` events
({"state": "user_turn"|"agent_turn"}).

Billing: Pro-only gate (Service.LIVE_COACH policy). Credits are metered by
elapsed voice minutes at session end (VOICE_AGENT_MIN_PER_CREDIT).
"""
import asyncio
import base64
import json
import logging
import math
import time
from enum import Enum
from typing import Optional, List, Dict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import settings
from app.middleware.auth import decode_token
from app.services.ws_ticket_service import redeem_ws_ticket
from app.services import voice_agent_service as va
from app.services.access_control import can_access, Service

logger = logging.getLogger(__name__)

router = APIRouter()


async def _safe_send(websocket: WebSocket, payload: dict) -> None:
    try:
        await websocket.send_json(payload)
    except Exception as e:
        logger.warning(f"[VoiceAgentWS] send '{payload.get('type', '?')}' failed: {e}")


# Soft cap on one agent reply (Ollama text + Orpheus TTS). On expiry the
# turn is truncated, the browser gets an error, and the mic reopens — the
# session itself survives.
VOICE_REPLY_TIMEOUT_SEC = 30.0

REPLY_TIMEOUT_MESSAGE = "The reply took too long. Please try again."


class TurnState(Enum):
    # Values are the wire strings sent in `turn_state` events.
    LISTENING = "user_turn"    # mic open — partials/finals processed
    REPLYING = "agent_turn"    # mic hard-locked — user audio discarded


class VoiceTurnController:
    """Strict turn-based state machine for one voice-agent session.

    The controller owns the reply lock (serializes agent replies) AND the
    turn state (decides whether user speech is heard at all). The lock is
    the safety net for races; the state is the source of truth the route
    consults before forwarding audio or scheduling turns.
    """

    def __init__(
        self,
        websocket: WebSocket,
        *,
        history: List[Dict[str, str]],
        turns: List[Dict],
        session_start: float,
        persona: str,
        user_name: str,
        reply_timeout: float = VOICE_REPLY_TIMEOUT_SEC,
    ):
        self.websocket = websocket
        self.history = history
        self.turns = turns
        self.session_start = session_start
        self.persona = persona
        self.user_name = user_name
        self.reply_timeout = reply_timeout
        self.state = TurnState.LISTENING
        self.reply_lock = asyncio.Lock()

    @property
    def listening(self) -> bool:
        return self.state is TurnState.LISTENING

    async def announce_state(self) -> None:
        await _safe_send(self.websocket, {"type": "turn_state", "state": self.state.value})

    async def handle_turn(self, user_text: str) -> None:
        """Run one full agent turn for a completed user utterance."""
        if not self.listening:
            return  # straggler final that slipped past the callback gate
        async with self.reply_lock:
            if not self.listening:
                return
            # Promote the finished user utterance to the final user turn.
            elapsed = round(time.time() - self.session_start, 2)
            self.history.append({"role": "user", "text": user_text})
            self.turns.append({"role": "user", "start": elapsed, "end": elapsed, "text": user_text})
            await _safe_send(self.websocket, {"type": "transcript_user", "text": user_text})

            self.state = TurnState.REPLYING
            await self.announce_state()
            try:
                await asyncio.wait_for(self._reply(user_text), timeout=self.reply_timeout)
            except asyncio.TimeoutError:
                logger.warning(
                    f"[VoiceAgentWS] agent reply exceeded {self.reply_timeout:.0f}s — truncating turn"
                )
                await _safe_send(self.websocket, {"type": "error", "message": REPLY_TIMEOUT_MESSAGE})
            finally:
                self.state = TurnState.LISTENING
                await self.announce_state()

    async def _reply(self, user_text: str) -> None:
        reply = await va.generate_reply(user_text, self.history, self.persona, self.user_name)
        if not reply:
            return
        self.history.append({"role": "agent", "text": reply})
        reply_elapsed = round(time.time() - self.session_start, 2)
        self.turns.append({"role": "assistant", "start": reply_elapsed, "end": reply_elapsed, "text": reply})
        await _safe_send(self.websocket, {"type": "agent_reply", "text": reply})

        # Synthesize English speech (Orpheus). Best-effort — a TTS failure
        # still leaves the text reply on screen. A TTS *hang* is cancelled
        # by the turn timeout above (CancelledError is not caught here).
        try:
            from app.services.orpheus_service import synthesize
            audio = await asyncio.to_thread(synthesize, reply)
            b64 = base64.b64encode(audio).decode("ascii")
            await _safe_send(self.websocket, {"type": "agent_audio", "audio_b64": b64, "format": "wav"})
        except Exception as e:
            logger.warning(f"[VoiceAgentWS] TTS failed (text still sent): {e}")


def _make_stt_callbacks(controller: VoiceTurnController, websocket: WebSocket, loop):
    """Build the AssemblyAI callbacks, gated on the turn state.

    Called from AAI's reader thread, so results are marshalled onto the
    event loop. While the agent is replying, both callbacks drop their
    input — the user cannot be heard mid-reply.
    """

    def on_partial(text: str):
        if not controller.listening:
            return
        asyncio.run_coroutine_threadsafe(
            _safe_send(websocket, {"type": "partial_user", "text": text}), loop
        )

    def on_final(text: str, audio_start: float, audio_end: float = 0.0):
        cleaned = (text or "").strip()
        if len(cleaned) < 2:
            return  # ignore noise / empty turns
        if not controller.listening:
            return
        asyncio.run_coroutine_threadsafe(controller.handle_turn(cleaned), loop)

    return on_partial, on_final


@router.websocket("/ws/voice-agent")
async def voice_agent_ws(websocket: WebSocket):
    # ── Auth (decode BEFORE accept, like /ws/live) ──────────────────────
    # F-001: single-use ?ticket= first; legacy ?token= JWT until Phase 3.
    ticket = websocket.query_params.get("ticket")
    if ticket:
        ticket_user = redeem_ws_ticket(ticket)
        if not ticket_user:
            await websocket.close(code=4001, reason="Invalid or expired ticket")
            return
        payload = {"sub": ticket_user, "via_ws_ticket": True}
    else:
        token = websocket.query_params.get("token")
        if not token:
            await websocket.close(code=4001, reason="Missing auth token")
            return
        try:
            payload = decode_token(token)
        except Exception as e:
            logger.warning(f"[VoiceAgentWS] invalid token: {e}")
            await websocket.close(code=4001, reason="Invalid auth token")
            return
    user_id = payload.get("sub")
    if not user_id:
        await websocket.close(code=4001, reason="Invalid token payload")
        return

    # ── Premium (Pro) gate + credit precheck ────────────────────────────
    from app.services.user_service import (
        get_user_profile,
        get_available_credits,
        get_paid_credits,
        has_active_trial,
    )
    try:
        profile = get_user_profile(user_id)
    except Exception:
        profile = {"subscription_tier": "free"}
    if not can_access(profile, Service.LIVE_COACH):
        await websocket.close(code=4003, reason="Voice AI is available on the Pro plan or during your free trial")
        return
    # Paid-only billing (2026-07-05): Voice AI bills pro→basic, never free
    # credits — except active-trial users, who have no paid pools and ride
    # free credits for the trial's duration.
    on_trial = has_active_trial(profile)
    balance = get_available_credits(user_id) if on_trial else get_paid_credits(user_id)
    if balance < 1:
        await websocket.close(code=4003, reason="No credits available")
        return

    await websocket.accept()

    aai_session = None
    aai_key_label = None
    profile_id: Optional[str] = None
    persona = ""
    history: List[Dict[str, str]] = []
    # Structured turns for persistence — same segment shape as Live transcripts
    # ({start,end,text}) with `role` in place of the retired speaker_label.
    turns: List[Dict] = []
    session_start = time.time()
    user_name = va.get_user_display_name(profile)
    import uuid as _uuid
    voice_session_id = str(_uuid.uuid4())

    try:
        # ── Start message: {type:"start", profile_id?} ─────────────────
        start_msg = await asyncio.wait_for(websocket.receive_text(), timeout=30)
        start_data = json.loads(start_msg)
        if start_data.get("type") != "start":
            await _safe_send(websocket, {"type": "error", "message": "Expected {type:'start'}"})
            await websocket.close(code=4002)
            return
        raw_pid = start_data.get("profile_id")
        profile_id = raw_pid.strip() if isinstance(raw_pid, str) and raw_pid.strip() else None
        persona = await va.get_persona(profile_id)

        # ── Acquire AssemblyAI streaming key ───────────────────────────
        from app.services.assemblyai_service import AssemblyAIRealtimeSession
        from app.services.assemblyai_key_pool import get_assemblyai_key_pool
        aai_pool = get_assemblyai_key_pool()
        try:
            aai_key, aai_key_label = aai_pool.acquire_key()
        except RuntimeError:
            await _safe_send(websocket, {"type": "error", "message": "Voice AI is busy right now. Please try again shortly."})
            await websocket.close(code=4003)
            return

        loop = asyncio.get_event_loop()

        controller = VoiceTurnController(
            websocket,
            history=history,
            turns=turns,
            session_start=session_start,
            persona=persona,
            user_name=user_name,
        )
        on_partial, on_final = _make_stt_callbacks(controller, websocket, loop)

        def on_aai_error(msg: str):
            lowered = (msg or "").lower()
            if any(t in lowered for t in ("401", "403", "unauthorized", "forbidden", "limit", "exceed")):
                aai_pool.report_auth_failure(aai_key_label)
            asyncio.run_coroutine_threadsafe(
                _safe_send(websocket, {"type": "error", "message": msg}), loop
            )

        aai_session = AssemblyAIRealtimeSession(
            on_partial=on_partial,
            on_final=on_final,
            on_error=on_aai_error,
            api_key=aai_key,
        )
        ok = await aai_session.connect()
        if not ok:
            await _safe_send(websocket, {"type": "error", "message": "Could not connect to speech service."})
            await websocket.close(code=1011)
            return

        await _safe_send(websocket, {"type": "ready"})
        await controller.announce_state()  # turn_state: user_turn — mic open

        # ── Relay browser PCM -> AssemblyAI ────────────────────────────
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            if "bytes" in message and message["bytes"] is not None:
                # Hard lock: audio sent while the agent is replying is
                # discarded — it never reaches the STT service.
                if controller.listening:
                    await aai_session.send_audio(message["bytes"])
            elif "text" in message and message["text"] is not None:
                try:
                    data = json.loads(message["text"])
                except Exception:
                    continue
                if data.get("type") == "stop":
                    break

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.error(f"[VoiceAgentWS] session error: {e}")
    finally:
        # Terminate AssemblyAI + release the key.
        if aai_session is not None:
            try:
                await aai_session.terminate()
            except Exception:
                pass
        if aai_key_label is not None:
            try:
                from app.services.assemblyai_key_pool import get_assemblyai_key_pool
                get_assemblyai_key_pool().release_key(aai_key_label)
            except Exception:
                pass
        # ── Empty-session guard (mirrors live finalize_session) ────────
        # A session with ZERO user turns saves nothing and bills nothing.
        user_turns = [t for t in turns if t.get("role") == "user"]
        if not user_turns:
            logger.info("[VoiceAgentWS] session ended EMPTY — no transcript, no charge")
        else:
            # ── Credit metering: charge for elapsed voice minutes ──────
            credits = 0
            try:
                elapsed_min = (time.time() - session_start) / 60.0
                per_credit = max(1, settings.VOICE_AGENT_MIN_PER_CREDIT)
                credits = math.ceil(elapsed_min / per_credit) if elapsed_min > 0 else 0
                if credits > 0:
                    from app.services.user_service import consume_transcription_credit
                    consume_transcription_credit(
                        user_id, amount=float(credits), paid_only=not on_trial
                    )
            except Exception as e:
                logger.warning(f"[VoiceAgentWS] credit metering failed: {e}")

            # ── Persist the conversation as a 'voice_ai' transcript ────
            try:
                va.save_voice_ai_transcript(
                    user_id=user_id,
                    session_id=voice_session_id,
                    turns=turns,
                    duration_seconds=time.time() - session_start,
                    credits_used=float(credits),
                )
            except Exception as e:
                logger.error(f"[VoiceAgentWS] failed to save voice_ai transcript: {e}")
