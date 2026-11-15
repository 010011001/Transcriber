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

Billing: Pro-only gate (Service.VOICE_AGENT policy — Voice AI is an API-first
product as of 2026-07-16). Credits are metered at session end:
VOICE_AGENT_CREDITS_PER_BLOCK per started VOICE_AGENT_BLOCK_MINUTES block.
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


def _wav_duration_seconds(audio: bytes) -> float:
    """Playback length of a WAV clip, from its own header. 0.0 if unreadable.

    Used to hold the idle countdown while the assistant is still talking. Reads
    the header rather than assuming a sample rate, because Orpheus has changed
    its output rate before and a hardcoded divisor would silently drift.
    """
    if not audio:
        return 0.0
    try:
        import io
        import wave
        with wave.open(io.BytesIO(audio), "rb") as wf:
            rate = wf.getframerate() or 0
            width = wf.getsampwidth() or 2
            channels = wf.getnchannels() or 1
            frames = wf.getnframes()
            if rate <= 0:
                return 0.0
            by_header = frames / float(rate)
            # ⚠️ Never trust nframes alone. Groq's raw TTS response carries
            # nframes = 2147483647 (INT32_MAX) as a streaming placeholder, which
            # would compute to ~89000 SECONDS. speaking_until would then sit a
            # day in the future: the idle watchdog could never fire and an
            # agent-initiated close could never complete, holding the session
            # open and billing. The byte count cannot lie, so it wins whenever
            # the header claims more audio than the payload can hold.
            by_bytes = max(0, len(audio) - 44) / float(rate * width * channels)
            return min(by_header, by_bytes) if by_bytes > 0 else by_header
    except Exception:
        # Not a parseable WAV — better to not stall the watchdog at all than to
        # guess a duration and risk holding a dead session open.
        return 0.0


# Soft cap on one agent reply (Ollama text + Orpheus TTS). On expiry the
# turn is truncated, the browser gets an error, and the mic reopens — the
# session itself survives.
VOICE_REPLY_TIMEOUT_SEC = 30.0

REPLY_TIMEOUT_MESSAGE = "The reply took too long. Please try again."

# What to say when the model hands back nothing at all. Deliberately a question:
# it keeps the caller's turn open and invites the one input that recovers the
# conversation, rather than an apology that leaves them guessing whose turn it is.
EMPTY_REPLY_RECOVERY = "Sorry, I didn't catch that — could you say it again?"

# Said INSTEAD of the line above once it has already been used and the model
# came back empty again. Repeating the first line verbatim is what turns one
# missed turn into a conversation that reads as a stuck record — reported live
# as the assistant looping "Sorry, I didn't catch that". A second failure is
# rarely the caller mumbling, so this stops asking them to repeat themselves
# and offers the way out instead.
EMPTY_REPLY_ESCALATION = (
    "I'm still having trouble hearing you. You can type your message instead, "
    "or tell me in a few words what you need and I'll take it from there."
)

# Said once when speech synthesis stops working mid-call. Names what broke, what
# still works, and what they can do — a visitor who is only told "voice is
# unavailable" does not know whether the mic still works or whether to start
# over. It does, and they should not.
VOICE_DEGRADED_MESSAGE = (
    "My voice isn't working right now, so I'll reply in text from here. "
    "You can keep speaking or type — I can still hear you."
)

# Ceiling on how long the mic stays locked waiting for a reply to finish
# playing. A corrupt WAV header once computed a duration of ~89000 SECONDS
# (see _wav_duration_seconds); without a cap that would wedge the conversation
# forever. Replies are capped at a couple of sentences, so anything beyond this
# is a bug, and reopening the mic slightly early beats never reopening it.
MAX_PLAYBACK_WAIT_SEC = 30.0


class TurnState(Enum):
    # Values are the wire strings sent in `turn_state` events.
    LISTENING = "user_turn"    # mic open — partials/finals processed
    REPLYING = "agent_turn"    # mic hard-locked — user audio discarded


# How long a form on screen buys before the idle wind-down resumes. Long
# enough to find an email address on a phone, short enough that an ignored form
# does not keep a dead call alive.
TYPING_GRACE_SEC = 75.0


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
        tool_context=None,
    ):
        self.websocket = websocket
        self.history = history
        self.turns = turns
        self.session_start = session_start
        self.persona = persona
        self.user_name = user_name
        self.reply_timeout = reply_timeout
        self.tool_context = tool_context
        self.state = TurnState.LISTENING
        self.reply_lock = asyncio.Lock()
        # Idle wind-down. `last_heard` is bumped by ANY sign of speech —
        # including a partial — because someone mid-sentence is plainly still
        # there even though no turn has finalised yet.
        self.last_heard = time.time()
        self.idle_nudges = 0
        # Set when the assistant itself decided the conversation is over (see
        # va.split_end_signal). The watchdog closes the socket once the farewell
        # has finished playing, instead of leaving a finished call open to be
        # asked "Are you still there?".
        self.ended_by_agent = False
        # Whether the "anything else I can help with?" check-in has been made.
        # A call may only be closed after it has — see split_end_signal.
        self.wrap_asked = False
        # Voice degradation. TTS can break mid-conversation — Groq keys losing
        # their model-terms acceptance, a provider wobble, a timeout — and the
        # reply TEXT is delivered either way. Before this, the visitor simply
        # stopped hearing anything with no explanation, and every later turn
        # still paid the full TTS timeout while the mic stayed locked.
        #
        # So: say so once, then stop trying. `text_only` makes the rest of the
        # call a text conversation the visitor can still SPEAK into (STT is
        # untouched) — degrading the reply channel, not the whole session.
        self.tts_failures = 0
        self.text_only = False
        # Consecutive turns where the model handed back nothing. Reset by any
        # real reply, so two bad turns an hour apart never escalate.
        self.empty_replies = 0
        # Asked once per call. A form that reappears every turn is worse
        # than the mis-hearing it is trying to prevent.
        self.asked_for_typed_contact = False
        # Someone typing an email address is not idle, but they are silent, and
        # the wind-down below cannot tell the difference: it would interrupt
        # them with "Are you still there?" after fifteen seconds — while they
        # are answering the question. So showing the form buys a grace window.
        # Bounded, so a form nobody fills in cannot hold a call open forever.
        self.typing_until = 0.0
        # Wall-clock time the audio we have SENT will finish playing.
        #
        # The state machine returns to LISTENING as soon as the server has
        # finished SENDING a reply, but the client then plays that audio for
        # several more seconds. Measuring idleness from `last_heard` alone
        # therefore started the countdown while the assistant was still
        # talking, and a long reply got interrupted by "Are you still there?"
        # — reported from the widget. The user cannot answer during that window
        # and should not be judged for not answering.
        self.speaking_until = 0.0

    def note_heard(self) -> None:
        """Called on any speech from the user. Resets the idle countdown."""
        self.last_heard = time.time()
        self.idle_nudges = 0

    def note_speaking(self, audio: bytes, append: bool = False) -> float:
        """Record that `audio` was sent, so the idle clock waits it out.

        Returns the clip's duration in seconds. The server knows this exactly —
        it is holding the WAV — so nothing has to be guessed or round-tripped
        from the client.

        append=True for a chunk that plays AFTER what is already queued. A
        reply is now spoken in pieces, and they play back to back, so their
        durations add. Taking the max instead would have the mic reopen partway
        through the answer — the caller talks over it, and the turn is lost.
        """
        duration = _wav_duration_seconds(audio)
        # +0.5s for the hop to the browser and the gap before someone starts
        # replying to what they just finished hearing.
        if append:
            base = max(self.speaking_until, time.time())
            self.speaking_until = base + duration
        else:
            self.speaking_until = max(self.speaking_until, time.time() + duration + 0.5)
        return duration

    async def await_playback(self) -> None:
        """Block until the audio we last sent should have finished playing.

        `speaking_until` is derived from the WAV's real duration plus a small
        transport allowance, so this is an upper bound on when the user stops
        hearing the agent. Capped so a malformed duration cannot wedge the turn
        loop — a stuck conversation is worse than a slightly early mic.

        The browser gates its own mic on actual playback (useVoiceAgent), which
        is strictly more accurate. This is the server-side floor: it protects
        the turn even against a client that does not, and it is what keeps
        `listening` honest for the audio-routing path.
        """
        remaining = self.speaking_until - time.time()
        if remaining > 0:
            await asyncio.sleep(min(remaining, MAX_PLAYBACK_WAIT_SEC))

    @property
    def listening(self) -> bool:
        return self.state is TurnState.LISTENING

    async def announce_state(self) -> None:
        await _safe_send(self.websocket, {"type": "turn_state", "state": self.state.value})

    async def handle_turn(self, user_text: str) -> None:
        """Run one full agent turn for a completed user utterance."""
        if not self.listening:
            # A whole utterance is being thrown away here. That is intended for a
            # straggler final arriving microseconds after a turn starts, but when
            # the agent turn ran long (see the TTS ceiling in _reply) it silently
            # ate THREE consecutive visitor messages — the transcript recorded
            # them with no reply and the visitor asked "why you no longer
            # responding". Log it: this must never be invisible again.
            logger.warning(
                f"[VoiceAgentWS] dropped a user turn while agent was replying: "
                f"{(user_text or '')[:60]!r}"
            )
            return
        async with self.reply_lock:
            if not self.listening:
                logger.warning(
                    f"[VoiceAgentWS] dropped a user turn at the lock: "
                    f"{(user_text or '')[:60]!r}"
                )
                return
            # A dictated phone number arrives from the STT as WORDS — "one,
            # two, three, four, five" — which reads badly on screen and is
            # useless as the `phone` argument to a booking tool. Collapsed here,
            # once, so the transcript, the history and the model all see the
            # same digits. Only runs of 4+ digit words collapse, so "one
            # appointment" is left alone.
            user_text = va.collapse_spoken_digits(user_text)
            # Same idea for a dictated email: nobody says "@", so it
            # arrives as "at" or - observed live - not at all, leaving
            # "Raymark gmail.com" to be stored as the address.
            user_text = va.normalize_spoken_email(user_text)

            # Promote the finished user utterance to the final user turn.
            elapsed = round(time.time() - self.session_start, 2)
            self.history.append({"role": "user", "text": user_text})
            self.turns.append({"role": "user", "start": elapsed, "end": elapsed, "text": user_text})
            await _safe_send(self.websocket, {"type": "transcript_user", "text": user_text})

            self.state = TurnState.REPLYING
            await self.announce_state()
            budget = (settings.VOICE_REPLY_TIMEOUT_TOOLS_SEC
                      if self.tool_context else self.reply_timeout)
            try:
                await asyncio.wait_for(self._reply(user_text), timeout=budget)
            except asyncio.TimeoutError:
                logger.warning(
                    f"[VoiceAgentWS] agent reply exceeded {budget:.0f}s — truncating turn"
                )
                await _safe_send(self.websocket, {"type": "error", "message": REPLY_TIMEOUT_MESSAGE})
            finally:
                # Hold the mic until the reply has finished PLAYING, not merely
                # finished sending. _reply() returns the moment the audio is
                # dispatched over the socket, so flipping straight to LISTENING
                # reopened the mic while several seconds of speech were still
                # coming out of the user's speakers — they could talk over the
                # agent, and the mic re-transcribed the agent's own voice back
                # into the conversation. speaking_until already holds the exact
                # end time; it is computed from the WAV we just sent.
                await self.await_playback()
                self.state = TurnState.LISTENING
                await self.announce_state()

    async def speak_aside(self, message: str) -> None:
        """Say something that is NOT a conversational turn.

        Used for the tool filler ("let me check the calendar") and the idle
        nudges. Deliberately kept out of history and out of the saved
        transcript: "Are you still there?" is stage direction, not content, and
        feeding it back to the model would pollute the conversation it is
        reasoning from.
        """
        await _safe_send(self.websocket, {"type": "agent_filler", "text": message})
        try:
            from app.services.orpheus_service import synthesize
            audio = await asyncio.to_thread(synthesize, message)
            # Hold the idle clock for as long as this plays — a nudge must not
            # be able to talk over itself.
            self.note_speaking(audio)
            await _safe_send(self.websocket, {
                "type": "agent_audio",
                "audio_b64": base64.b64encode(audio).decode("ascii"),
                "format": "wav",
            })
        except Exception as e:
            logger.warning(f"[VoiceAgentWS] filler TTS failed (text still sent): {e}")

    async def _reply(self, user_text: str) -> None:
        reply = await va.generate_reply(
            user_text, self.history, self.persona, self.user_name,
            channel=va.VOICE_CHANNEL,
            tool_context=self.tool_context,
            on_tool_start=self.speak_aside if self.tool_context else None,
        )
        if not reply:
            # NEVER return silently here. generate_reply yields "" whenever the
            # model produces empty content — no exception, nothing logged — and
            # this used to just `return`. The visitor got no text, no audio and
            # no error while the widget still said "Listening… speak now", so
            # they carried on talking to a session that had stopped answering.
            #
            # Observed 2026-08-05 on the dental-clinic widget: a caller read out
            # a phone number, the model returned empty twice in a row, and the
            # conversation died in place until the idle watchdog hung up 30s
            # later. Saying SOMETHING keeps the call alive and asks for the one
            # thing that will fix it.
            from app.services.silent_errors import swallow
            swallow(RuntimeError("empty model reply"), "voice.reply.empty",
                    channel=va.VOICE_CHANNEL, user_text=user_text[:80])
            logger.warning(
                f"[VoiceAgentWS] model returned an EMPTY reply — recovering with a "
                f"prompt instead of going silent (heard: {user_text[:80]!r})"
            )
            self.empty_replies += 1
            reply = (EMPTY_REPLY_RECOVERY if self.empty_replies == 1
                     else EMPTY_REPLY_ESCALATION)
        else:
            self.empty_replies = 0
        # The assistant can decide the conversation is finished. Markers are
        # stripped before anything reaches the screen or the TTS — nobody should
        # hear a caller be read "[[END_CHAT]]". Two steps: it must first ask
        # whether there is anything else, and may only hang up once the caller
        # says there isn't. wrap_asked is that memory for this call.
        # Dictated contact details are the one thing speech-to-text gets wrong
        # silently, so offer a box and let them TYPE it. Driven by the reply
        # that is about to be spoken — an assistant asking for an email is the
        # moment to offer one — and by any note the booking tool left on the
        # context, which cannot reach this socket itself.
        await self._maybe_request_typed_contact(reply)
        reply, self.wrap_asked, ended = va.split_end_signal(
            reply, already_asked=self.wrap_asked, user_text=user_text,
        )
        if not reply:
            reply = "Thanks for calling. Goodbye!"
        self.ended_by_agent = ended

        self.history.append({"role": "agent", "text": reply})
        reply_elapsed = round(time.time() - self.session_start, 2)
        self.turns.append({"role": "assistant", "start": reply_elapsed, "end": reply_elapsed, "text": reply})
        await _safe_send(self.websocket, {"type": "agent_reply", "text": reply})

        # Synthesize English speech (Orpheus). Best-effort — a TTS failure
        # still leaves the text reply on screen. A TTS *hang* is cancelled
        # by the turn timeout above (CancelledError is not caught here).
        # ⚠️ The turn stays REPLYING until this returns, and user speech is
        # DISCARDED for that whole window. So TTS gets a hard ceiling of its own:
        # orpheus_service retries across up to 10 keys, and with keys missing
        # Groq's model-terms acceptance that ran for tens of seconds — long
        # enough that three consecutive visitor messages were dropped while the
        # widget showed "Speaking…". The reply text is already delivered above,
        # so abandoning the audio costs a spoken sentence; NOT abandoning it
        # costs the rest of the conversation.
        # Once the session has gone text-only there is nothing to gain from
        # trying again: it would cost another full TTS timeout per turn with the
        # mic locked for all of it, which is what made a broken-TTS call feel
        # dead rather than merely quiet.
        if self.text_only:
            return

        try:
            from app.services.orpheus_service import synthesize
            # Speak the first sentence on its own, then the rest. Synthesizing
            # the whole reply before sending anything meant the caller watched
            # the text sit there for several seconds in silence — most of it
            # spent transferring a WAV that can run past a megabyte. The first
            # chunk comes back in well under a second and plays while the rest
            # is still being made.
            chunks = va.speech_chunks(reply) or [reply]
            for index, chunk in enumerate(chunks):
                audio = await asyncio.wait_for(
                    asyncio.to_thread(synthesize, chunk),
                    timeout=settings.VOICE_TTS_TIMEOUT_SEC,
                )
                b64 = base64.b64encode(audio).decode("ascii")
                # The idle countdown must start when this FINISHES playing, not
                # when we finish sending it — otherwise a long reply gets
                # interrupted by "Are you still there?" mid-sentence. Chunks
                # play back to back, so their durations ADD.
                self.note_speaking(audio, append=index > 0)
                await _safe_send(self.websocket, {
                    "type": "agent_audio", "audio_b64": b64, "format": "wav",
                    "seq": index, "final": index == len(chunks) - 1,
                })
            self.tts_failures = 0        # a good turn clears the streak
        except asyncio.TimeoutError:
            # Give the mic back NOW. Text-only is a working conversation.
            logger.warning(
                f"[VoiceAgentWS] TTS exceeded {settings.VOICE_TTS_TIMEOUT_SEC}s — "
                f"delivering text only and reopening the mic"
            )
            await self._degrade_voice("timeout")
        except Exception as e:
            logger.warning(f"[VoiceAgentWS] TTS failed (text still sent): {e}")
            await self._degrade_voice("error")

    async def _maybe_request_typed_contact(self, reply: str = "") -> None:
        """Ask the client to show a small form, once per call.

        Two triggers, because one of them is not enough:

          - the booking tool refused for want of a contact detail, and
          - the assistant is ASKING for one in this very reply.

        The second is the one that would have caught the original incident. The
        booking that arrived at "Raymark.foliorina@gmail.com" had an email all
        along — a mis-heard one — so nothing was ever missing and the first
        trigger would have stayed silent. The form has to be there while the
        address is being dictated, not after something notices it is absent.

        Once per call, deliberately: a box that reappears every turn is worse
        than the problem. If they ignore it the conversation carries on exactly
        as before, and they can still say the address out loud.
        """
        ctx = self.tool_context
        if not ctx:
            return
        # Popped unconditionally: a flag left behind would fire a turn later,
        # against a reply that has nothing to do with it.
        fields = (ctx.extra or {}).pop("needs_typed_contact", None)
        if not fields and reply:
            fields = va.asks_for_contact(reply)
        if not fields or self.asked_for_typed_contact:
            return
        self.asked_for_typed_contact = True
        self.typing_until = time.time() + TYPING_GRACE_SEC
        await _safe_send(self.websocket, {
            "type": "request_details",
            "fields": fields,
            "message": "Typing these is safer than saying them out loud.",
        })

    async def _wait_until_listening(self, limit: float = TYPING_GRACE_SEC) -> bool:
        """Hold until the agent has finished its reply, so a typed answer is
        queued rather than thrown away. Bounded: a turn that never ends is a
        broken call, and waiting forever on it helps nobody."""
        deadline = time.time() + limit
        while not self.listening and time.time() < deadline:
            await asyncio.sleep(0.15)
        return self.listening

    async def submit_typed_contact(self, email: str = "", phone: str = "") -> None:
        """Take contact details the caller TYPED and carry on the conversation.

        Fed in as an ordinary turn so everything downstream is unchanged - the
        model sees it, the tools receive it, the transcript records it. The only
        difference is that these characters came from a keyboard, so they are
        exactly what the person meant.
        """
        email, phone = (email or "").strip(), (phone or "").strip()
        if not email and not phone:
            return
        # The form appears at the same moment the assistant starts speaking, so
        # a submission almost always lands mid-reply — and handle_turn DROPS
        # anything that arrives then, by design, to stop the agent answering its
        # own voice. That rule must not apply here: this is a button press, not
        # a straggler from the microphone, and silently discarding it would
        # leave the visitor staring at a form that did nothing.
        if not await self._wait_until_listening():
            logger.warning("[VoiceAgentWS] typed contact details waited out the reply")
            return
        self.typing_until = 0.0
        parts = []
        if email:
            parts.append("my email is " + email)
        if phone:
            parts.append("my phone number is " + phone)
        typed = "To be exact, " + " and ".join(parts) + "."
        logger.info("[VoiceAgentWS] caller typed their contact details")
        # No transcript line here: handle_turn puts every user turn on screen,
        # and sending one too meant the visitor watched their own address
        # appear twice. Seen in the live call this was built for.
        await self.handle_turn(typed)

    async def _degrade_voice(self, reason: str) -> None:
        """Tell the visitor why the replies went quiet, once, and stop trying.

        The reply text is already on their screen, so the conversation still
        works — but silence with no explanation reads as "this is broken", and
        they sit waiting for a voice that is never coming. One clear line turns
        a dead-feeling call into a working text chat they can still talk into.

        Announced on the FIRST failure so nobody waits in the dark, and after
        VOICE_TTS_FAILURES_BEFORE_TEXT the session stops attempting TTS at all.
        A single blip therefore costs one notice and recovers on the next turn;
        a genuinely broken provider costs one notice and then gets out of the way.
        """
        self.tts_failures += 1
        went_text_only = (
            not self.text_only
            and self.tts_failures >= settings.VOICE_TTS_FAILURES_BEFORE_TEXT
        )
        if went_text_only:
            self.text_only = True
            logger.warning(
                f"[VoiceAgentWS] {self.tts_failures} consecutive TTS failures "
                f"({reason}) — session is text-only from here"
            )
        if self.tts_failures == 1 or went_text_only:
            from app.services.silent_errors import swallow
            swallow(RuntimeError(f"tts unavailable: {reason}"), "voice.tts.degraded",
                    failures=self.tts_failures, text_only=self.text_only)
            await _safe_send(self.websocket, {
                "type": "voice_degraded",
                "reason": reason,
                "text_only": self.text_only,
                "message": VOICE_DEGRADED_MESSAGE,
            })


IDLE_NUDGES = [
    "Are you still there?",
    "I'll close this if I don't hear from you.",
]
IDLE_GOODBYE = "I'll let you go for now. Start again any time."


async def run_idle_watchdog(controller: "VoiceTurnController", websocket: WebSocket) -> None:
    """Nudge a silent caller, then release the session.

    A voice session bills per started block and holds an AssemblyAI streaming
    slot for its whole life, so one abandoned with the tab open charges the
    owner for nothing and takes capacity from someone who would use it. Silence
    also just sounds broken — a human receptionist would ask.

    Never fires while the agent is speaking: the user is not idle, they are
    listening. Runs as its own task and is cancelled on teardown.

    "Speaking" means UNTIL THE AUDIO FINISHES PLAYING, not until we finish
    sending it. The state machine flips back to LISTENING the moment the reply
    is on the wire, so the `not listening` check below covers only the time
    spent generating — the seconds the clip then spends playing in the browser
    looked exactly like a silent user. A long reply therefore got cut off by
    "Are you still there?", reported from the widget. `speaking_until` closes
    that window using the clip's real duration.
    """
    idle_seconds = max(5, settings.VOICE_IDLE_SECONDS)
    limit = max(0, settings.VOICE_IDLE_NUDGES)
    try:
        while True:
            await asyncio.sleep(1)
            now = time.time()
            # The assistant said goodbye. Wait for the farewell to finish
            # playing, then hang up — no nudges, no waiting out the timeout.
            if getattr(controller, "ended_by_agent", False):
                if now < controller.speaking_until:
                    continue
                await _safe_send(websocket, {"type": "session_ending", "reason": "completed"})
                try:
                    await websocket.close(code=1000)
                except Exception:
                    pass
                return
            if not controller.listening or now < controller.speaking_until:
                # Mid-reply, or the reply is still playing: not silence, just
                # their turn to listen. Push the clock forward so the nudge
                # lands after they have had a chance to answer, not the instant
                # the agent stops talking.
                controller.last_heard = now
                continue
            if now - controller.last_heard < idle_seconds:
                continue
            if now < controller.typing_until:
                # A form is on screen and they are filling it in. Silence here
                # is the visitor doing exactly what was asked of them.
                continue

            if controller.idle_nudges < limit:
                controller.idle_nudges += 1
                nudge = IDLE_NUDGES[min(controller.idle_nudges - 1, len(IDLE_NUDGES) - 1)]
                await controller.speak_aside(nudge)
                # Restart the countdown WITHOUT resetting the nudge counter —
                # note_heard() is only for real speech.
                controller.last_heard = time.time()
                continue

            await controller.speak_aside(IDLE_GOODBYE)
            await _safe_send(websocket, {"type": "session_ending", "reason": "idle"})
            # Let the goodbye actually finish before the socket goes. Was a flat
            # 2.5s guess; speak_aside now records the clip's real duration, so
            # wait that out instead of cutting the farewell off mid-word.
            await asyncio.sleep(max(0.0, controller.speaking_until - time.time()) or 2.5)
            try:
                await websocket.close(code=1000)
            except Exception:
                pass
            return
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.warning(f"[VoiceWS] idle watchdog stopped: {e}")


async def drain_final_turn(controller: "VoiceTurnController", aai_session,
                           timeout: float = 15.0) -> None:
    """Let speech already in flight become a reply before the session closes.

    AssemblyAI only emits a FINAL turn after a pause (400-2400ms, see
    ASSEMBLYAI_MIN_EOT_SILENCE / _MAX_TURN_SILENCE). So a user who finishes
    speaking and immediately hits stop had their last sentence thrown away: the
    socket tore down before end-of-turn ever fired, and nothing came back. From
    their side the assistant simply ignored them.

    Two things are needed. Silence must be FED to AssemblyAI — it detects the
    endpoint from audio, so merely stopping the stream leaves the turn open
    forever. Then the reply itself has to be awaited, since handle_turn runs as
    its own task.

    Bounded and best-effort throughout: a slow model must delay a clean shutdown,
    never block it.
    """
    try:
        # ~1.2s of 16kHz mono s16le silence, paced so it looks like real time
        # rather than one instant blob.
        chunk = b"\x00" * (16000 * 2 // 10)   # 100ms
        for _ in range(12):
            await aai_session.send_audio(chunk)
            await asyncio.sleep(0.1)

        # Give on_final a beat to fire and schedule the turn...
        await asyncio.sleep(0.4)
        # ...then wait for it. Acquiring the lock means any in-progress reply
        # has finished; if none started, this returns immediately.
        await asyncio.wait_for(_await_turn(controller), timeout=timeout)
    except asyncio.TimeoutError:
        logger.info("[VoiceWS] drain timed out — closing anyway")
    except Exception as e:
        logger.warning(f"[VoiceWS] drain failed (closing anyway): {e}")


async def _await_turn(controller: "VoiceTurnController") -> None:
    async with controller.reply_lock:
        return


def _make_stt_callbacks(controller: VoiceTurnController, websocket: WebSocket, loop):
    """Build the AssemblyAI callbacks, gated on the turn state.

    Called from AAI's reader thread, so results are marshalled onto the
    event loop. While the agent is replying, both callbacks drop their
    input — the user cannot be heard mid-reply.
    """

    def on_partial(text: str):
        if not controller.listening:
            return
        controller.note_heard()
        asyncio.run_coroutine_threadsafe(
            _safe_send(websocket, {"type": "partial_user", "text": text}), loop
        )

    def on_final(text: str, audio_start: float, audio_end: float = 0.0):
        cleaned = (text or "").strip()
        if len(cleaned) < 2:
            return  # ignore noise / empty turns
        if not controller.listening:
            return
        controller.note_heard()
        asyncio.run_coroutine_threadsafe(controller.handle_turn(cleaned), loop)

    return on_partial, on_final


@router.websocket("/ws/voice-agent")
async def voice_agent_ws(websocket: WebSocket):
    if not settings.ASSISTANT_VOICE_ENABLED:
        await websocket.accept()
        await websocket.send_json({'type':'error','message':'Voice conversations have been retired. Open Chat Assistant.'})
        await websocket.close(code=4004)
        return
    # ── Auth (verify BEFORE accept, like /ws/live) ──────────────────────
    # F-001 Phase 3: single-use ?ticket= is the only WS auth path.
    ticket = websocket.query_params.get("ticket")
    user_id = redeem_ws_ticket(ticket) if ticket else None
    if not user_id:
        await websocket.close(code=4001, reason="Invalid or expired ticket")
        return
    payload = {"sub": user_id, "via_ws_ticket": True}

    # ── Premium (Pro) gate + credit precheck ────────────────────────────
    from app.services.user_service import (
        get_user_profile,
        get_available_credits,
        get_paid_credits,
    )
    try:
        profile = get_user_profile(user_id)
    except Exception:
        profile = {"subscription_tier": "free"}
    if not can_access(profile, Service.VOICE_AGENT):
        await websocket.close(code=4003, reason="Voice AI is available on the Pro plan or during your free trial")
        return
    # 2026-07-16 billing: Voice AI draws trial → sub → addon (never the daily
    # file/URL pool) — get_paid_credits covers all three, trial included.
    balance = get_paid_credits(user_id)
    if balance < settings.VOICE_AGENT_CREDITS_PER_BLOCK:
        await websocket.close(code=4003, reason="No credits available")
        return

    await websocket.accept()

    aai_session = None
    aai_key_label = None
    idle_task = None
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
        # ── Capacity admission (tier-fair; Voice shares the AAI pool with Live) ──
        tier = (profile.get("subscription_tier", "free") if profile else "free")
        if va.get_active_voice_count() >= va.get_voice_allowance(tier):
            await _safe_send(websocket, {"type": "error", "message": va.VOICE_AT_CAPACITY_MESSAGE})
            await websocket.close(code=4003)
            return
        va.register_voice_session(voice_session_id)

        # ── Start message: {type:"start", profile_id?} ─────────────────
        start_msg = await asyncio.wait_for(websocket.receive_text(), timeout=30)
        start_data = json.loads(start_msg)
        if start_data.get("type") != "start":
            await _safe_send(websocket, {"type": "error", "message": "Expected {type:'start'}"})
            await websocket.close(code=4002)
            return
        raw_pid = start_data.get("profile_id")
        profile_id = raw_pid.strip() if isinstance(raw_pid, str) and raw_pid.strip() else None
        from app.services.assistant_ownership import require_owned_assistant
        try:
            await asyncio.to_thread(require_owned_assistant,user_id,profile_id)
        except ValueError:
            await websocket.close(code=4004,reason='Assistant not found')
            return
        persona = await va.get_persona(profile_id)

        # ── Acquire AssemblyAI streaming key ───────────────────────────
        from app.services.assemblyai_service import AssemblyAIRealtimeSession
        from app.services.assemblyai_key_pool import get_assemblyai_key_pool
        aai_pool = get_assemblyai_key_pool()
        try:
            aai_key, aai_key_label = aai_pool.acquire_key()
        except RuntimeError:
            await _safe_send(websocket, {"type": "error", "message": "Voice/Chat AI Assistant is busy right now. Please try again shortly."})
            await websocket.close(code=4003)
            return

        loop = asyncio.get_event_loop()

        from app.services.voice_tools import ToolContext
        from app.services.timezone_service import business_timezone
        controller = VoiceTurnController(
            websocket,
            history=history,
            turns=turns,
            session_start=session_start,
            persona=persona,
            user_name=user_name,
            tool_context=ToolContext(
                user_id=user_id,
                profile_id=profile_id,
                timezone=business_timezone(profile),
                channel=va.VOICE_CHANNEL,
                surface="app",
            ),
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
            # A conversation, not a transcript: wait for the caller to finish.
            conversational=True,
        )
        ok = await aai_session.connect()
        if not ok:
            await _safe_send(websocket, {"type": "error", "message": "Could not connect to speech service."})
            await websocket.close(code=1011)
            return

        await _safe_send(websocket, {"type": "ready"})
        await controller.announce_state()  # turn_state: user_turn — mic open
        # Release a silent session rather than billing it indefinitely.
        idle_task = asyncio.create_task(run_idle_watchdog(controller, websocket))

        # ── Relay browser PCM -> AssemblyAI ────────────────────────────
        _last_touch = time.time()
        while True:
            message = await websocket.receive()
            # Refresh the active-session TTL so capacity accounting stays live.
            _now = time.time()
            if _now - _last_touch > 30:
                va.touch_voice_session(voice_session_id)
                _last_touch = _now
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
                if data.get("type") == "contact_details":
                    await controller.submit_typed_contact(
                        data.get("email") or "", data.get("phone") or "")
                    continue
                if data.get("type") == "stop":
                    # Finish what they already said before tearing down.
                    await drain_final_turn(controller, aai_session)
                    break

    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.error(f"[VoiceAgentWS] session error: {e}")
    finally:
        if idle_task is not None:
            idle_task.cancel()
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
        # Clear the Voice AI active-session marker (capacity accounting).
        va.unregister_voice_session(voice_session_id)
        # ── Empty-session guard (mirrors live finalize_session) ────────
        # A session with ZERO user turns saves nothing and bills nothing.
        user_turns = [t for t in turns if t.get("role") == "user"]
        if not user_turns:
            logger.info("[VoiceAgentWS] session ended EMPTY — no transcript, no charge")
        else:
            # ── Credit metering: 12 credits per STARTED 3-min block ────
            # A session with user turns has started a block by definition, so
            # bill at least one (also guards Windows' coarse clock where a
            # very short session can measure exactly 0.0s elapsed).
            credits = 0
            try:
                elapsed_min = (time.time() - session_start) / 60.0
                block_min = max(1, settings.VOICE_AGENT_BLOCK_MINUTES)
                blocks = max(1, math.ceil(elapsed_min / block_min))
                credits = blocks * settings.VOICE_AGENT_CREDITS_PER_BLOCK
                if credits > 0:
                    from app.services.user_service import consume_transcription_credit
                    consume_transcription_credit(user_id, amount=float(credits))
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
