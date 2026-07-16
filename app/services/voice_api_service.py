"""Voice AI public-API session service (REST transport).

The browser Voice AI is a WebSocket loop (app/routes/voice_agent.py). This
module gives the SAME conversation the public API's REST shape:

    POST /api/v1/voice-ai/sessions            -> start (state in Redis)
    POST /api/v1/voice-ai/sessions/{id}/turn  -> one user turn -> one reply
    POST /api/v1/voice-ai/sessions/{id}/end   -> bill + save transcript

Deliberately reuses — never forks — the existing pieces:
  - persona + reply generation: voice_agent_service (get_persona/generate_reply)
  - STT: Groq Whisper batch (GroqWhisperService), one file per turn
  - TTS: orpheus_service.synthesize (best-effort, like the WS flow)
  - billing: consume_transcription_credit(amount=ceil(elapsed/VOICE_AGENT_BLOCK_MINUTES) * VOICE_AGENT_CREDITS_PER_BLOCK)
  - persistence: voice_agent_service.save_voice_ai_transcript (source_type='voice_ai')
  - staleness: sweep_stale_voice_api_sessions mirrors sweep_stale_live_sessions —
    an idle session past the grace window is ended exactly as if the caller
    had called /end (bill + save + cleanup), so abandoned sessions never
    linger unbilled or unsaved.

Empty-session guard (same rule as the WS flow and live finalize_session):
zero user turns => no transcript saved, no credits charged.
"""
import json
import logging
import math
import time
import uuid
from typing import Any, Dict, List, Optional

from app.config import settings
from app.services.redis_service import get_redis_client

logger = logging.getLogger(__name__)

SESSION_PREFIX = "voiceapi:session:"
TURNS_PREFIX = "voiceapi:turns:"

# Idle grace before the sweep ends an abandoned session (no /turn or /end).
# Mirrors the live sweep's philosophy: generous enough for slow callers,
# short enough that a crashed integration is closed out promptly.
STALE_GRACE_SEC = 600  # 10 min without activity => auto-end
# Hard Redis TTL safety net — MUST comfortably exceed STALE_GRACE_SEC plus
# several sweep cycles so the sweep (bill + save) always wins over key expiry.
SESSION_TTL_SEC = 7200  # 2h, same ceiling as LIVE_MAX_DURATION_SEC


class VoiceApiError(Exception):
    """Caller-facing error (mapped to 4xx by the route)."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _session_key(session_id: str) -> str:
    return f"{SESSION_PREFIX}{session_id}"


def _turns_key(session_id: str) -> str:
    return f"{TURNS_PREFIX}{session_id}"


def _get_session(session_id: str) -> Optional[Dict[str, str]]:
    redis_client = get_redis_client()
    raw = redis_client.hgetall(_session_key(session_id))
    if not raw:
        return None
    return {
        (k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
        for k, v in raw.items()
    }


def _load_turns(session_id: str) -> List[Dict]:
    redis_client = get_redis_client()
    return [
        json.loads(raw.decode() if isinstance(raw, bytes) else raw)
        for raw in redis_client.lrange(_turns_key(session_id), 0, -1)
    ]


def _append_turn(session_id: str, turn: Dict) -> None:
    redis_client = get_redis_client()
    redis_client.rpush(_turns_key(session_id), json.dumps(turn))
    redis_client.expire(_turns_key(session_id), SESSION_TTL_SEC)


def _touch(session_id: str) -> None:
    redis_client = get_redis_client()
    key = _session_key(session_id)
    redis_client.hset(key, "last_seen", str(time.time()))
    redis_client.expire(key, SESSION_TTL_SEC)


# The settle lock: the field HSETNX flips to claim exclusive settlement.
_SETTLE_LOCK_FIELD = "settle_lock"


def _claim_end(session_id: str) -> bool:
    """Atomically claim the right to settle this session. True only once.

    When N callers hit /end at once (a retry client, or a caller racing the
    sweep) they may all read status="active", so a plain read-then-HSET is not
    enough — both would settle and both would bill. HSETNX sets the field only
    if it does not yet exist and returns 1/0 in a single atomic server-side
    step, so exactly ONE caller gets 1.

    One subtlety: the winner deletes the whole session hash at the end of
    settlement. A very-late loser calling HSETNX AFTER that delete would
    recreate a phantom key and get 1 again. We defend against that by requiring
    the claimed hash to still carry the real session's `status` field — the
    phantom key has only our lock field. If it's missing, we lost the race to a
    winner who already cleaned up: drop the phantom key and return False.
    """
    redis_client = get_redis_client()
    key = _session_key(session_id)
    try:
        if not redis_client.hsetnx(key, _SETTLE_LOCK_FIELD, "1"):
            return False
        # Won the lock — but confirm we locked a live session, not a phantom
        # key our own HSETNX just conjured after the winner's cleanup.
        if not redis_client.hexists(key, "status"):
            redis_client.delete(key)  # remove the phantom we created
            return False
        return True
    except Exception as e:
        # Fail closed: if the claim can't be established, do NOT settle. A
        # missed bill is recoverable (the sweep re-runs); a double bill is not.
        logger.error(f"[VoiceAPI] claim-end failed for {session_id}: {e}")
        return False


def _get_active_voice_profile_id(user_id: str) -> Optional[str]:
    """The account's configured 'voice' persona — same one the browser uses.

    Prefers the active profile; falls back to the (single) voice profile if
    none is flagged active. None => the agent runs without personalization,
    identical to the WS flow with no profile selected.
    """
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        res = (
            client.from_("assistant_profiles")
            .select("id, is_active")
            .eq("user_id", user_id)
            .eq("mode", "voice")
            .order("is_active", desc=True)
            .limit(1)
            .execute()
        )
        rows = getattr(res, "data", None) or []
        return rows[0]["id"] if rows else None
    except Exception as e:
        logger.warning(f"[VoiceAPI] voice profile lookup failed (continuing without): {e}")
        return None


async def start_session(user_id: str, profile: Dict[str, Any]) -> Dict[str, Any]:
    """Create a REST voice session. Caller must already be gated (API key +
    VOICE_AGENT) and hold enough credits — mirrors the WS precheck."""
    from app.services import voice_agent_service as va

    profile_id = _get_active_voice_profile_id(user_id)
    persona = await va.get_persona(profile_id)
    user_name = va.get_user_display_name(profile)

    session_id = str(uuid.uuid4())
    now = time.time()
    redis_client = get_redis_client()
    redis_client.hset(_session_key(session_id), mapping={
        "user_id": user_id,
        "status": "active",
        "started_at": str(now),
        "last_seen": str(now),
        "profile_id": profile_id or "",
        "persona": persona,
        "user_name": user_name,
    })
    redis_client.expire(_session_key(session_id), SESSION_TTL_SEC)

    logger.info(f"[VoiceAPI] Session {session_id} started for user {user_id} "
                f"(profile={profile_id or 'none'})")
    return {
        "session_id": session_id,
        "idle_timeout_seconds": STALE_GRACE_SEC,
        "block_minutes": max(1, settings.VOICE_AGENT_BLOCK_MINUTES),
        "credits_per_block": settings.VOICE_AGENT_CREDITS_PER_BLOCK,
    }


def _transcribe_turn_audio(audio_bytes: bytes, filename: str) -> str:
    """One-shot STT for a turn's uploaded audio via Groq Whisper (batch)."""
    import os
    import tempfile

    suffix = os.path.splitext(filename or "")[1] or ".wav"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(audio_bytes)
        tmp_path = f.name
    try:
        from app.services.groq_whisper import GroqWhisperService
        segments = GroqWhisperService().transcribe_audio(tmp_path)
        return " ".join(s.get("text", "").strip() for s in segments if s.get("text")).strip()
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


async def run_turn(
    session_id: str,
    user_id: str,
    text: Optional[str] = None,
    audio_bytes: Optional[bytes] = None,
    audio_filename: str = "",
    synthesize_audio: bool = True,
) -> Dict[str, Any]:
    """One conversation turn: user input (text OR audio) -> agent reply.

    Reuses voice_agent_service.generate_reply — the stored turns double as the
    rolling history (role 'user'/'assistant' maps onto build_prompt's
    User/Assistant lines unchanged).
    """
    import asyncio
    import base64

    from app.services import voice_agent_service as va

    session = _get_session(session_id)
    if not session or session.get("status") != "active":
        raise VoiceApiError("Session not found or already ended.", status_code=404)
    if session.get("user_id") != user_id:
        raise VoiceApiError("Session not found or already ended.", status_code=404)

    user_text = (text or "").strip()
    if not user_text and audio_bytes:
        user_text = await asyncio.to_thread(_transcribe_turn_audio, audio_bytes, audio_filename)
    if len(user_text) < 2:
        raise VoiceApiError(
            "No speech detected. Send non-empty 'text' or an 'audio' file containing speech.",
            status_code=422,
        )

    history = _load_turns(session_id)
    started_at = float(session.get("started_at") or time.time())
    elapsed = round(time.time() - started_at, 2)
    _append_turn(session_id, {"role": "user", "start": elapsed, "end": elapsed, "text": user_text})

    reply = await va.generate_reply(
        user_text, history + [{"role": "user", "text": user_text}],
        session.get("persona", ""), session.get("user_name", ""),
    )
    if not reply:
        _touch(session_id)
        raise VoiceApiError("The agent could not generate a reply. Please retry this turn.", status_code=502)

    reply_elapsed = round(time.time() - started_at, 2)
    _append_turn(session_id, {"role": "assistant", "start": reply_elapsed, "end": reply_elapsed, "text": reply})
    _touch(session_id)

    # TTS is best-effort, exactly like the WS flow — a synth failure still
    # returns the text reply.
    reply_audio_b64 = None
    if synthesize_audio:
        try:
            from app.services.orpheus_service import synthesize
            audio = await asyncio.to_thread(synthesize, reply)
            reply_audio_b64 = base64.b64encode(audio).decode("ascii")
        except Exception as e:
            logger.warning(f"[VoiceAPI] TTS failed (text reply still returned): {e}")

    return {
        "session_id": session_id,
        "user_text": user_text,
        "reply_text": reply,
        "reply_audio_b64": reply_audio_b64,
        "audio_format": "wav" if reply_audio_b64 else None,
    }


def end_session(
    session_id: str,
    user_id: Optional[str] = None,
    end_at: Optional[float] = None,
) -> Dict[str, Any]:
    """End a session: bill elapsed time, save the transcript, clean up.

    user_id=None is the sweep path (trusts the stored owner). Billing and
    persistence are IDENTICAL to the WS handler's finally block: empty-session
    guard, ceil(elapsed_min / VOICE_AGENT_BLOCK_MINUTES) * CREDITS_PER_BLOCK, then
    save_voice_ai_transcript (source_type='voice_ai').
    """
    session = _get_session(session_id)
    if not session or session.get("status") != "active":
        raise VoiceApiError("Session not found or already ended.", status_code=404)
    owner = session.get("user_id")
    if user_id is not None and owner != user_id:
        raise VoiceApiError("Session not found or already ended.", status_code=404)

    redis_client = get_redis_client()
    # Claim the end atomically. The read above is only a fast-path reject; the
    # binding decision is this server-side compare-and-set. When two /end calls
    # race (or a caller races the sweep), both may have read status="active"
    # above, but only ONE wins _claim_end and runs settlement below. The loser
    # sees the same 404 a sequential double-end already returns — no bill, no
    # duplicate transcript.
    if not _claim_end(session_id):
        raise VoiceApiError("Session not found or already ended.", status_code=404)

    turns = _load_turns(session_id)
    started_at = float(session.get("started_at") or time.time())
    # end_at is the sweep path's last-activity timestamp, so an abandoned
    # session is billed to when the caller actually stopped, not to sweep time.
    duration_seconds = max(0.0, (end_at or time.time()) - started_at)

    credits = 0
    saved = False
    user_turns = [t for t in turns if t.get("role") == "user"]
    if not user_turns:
        logger.info(f"[VoiceAPI] Session {session_id} ended EMPTY — no transcript, no charge")
    else:
        try:
            elapsed_min = duration_seconds / 60.0
            block_min = max(1, settings.VOICE_AGENT_BLOCK_MINUTES)
            # Per STARTED block: a session with user turns has started one, so
            # bill at least a block even if the measured elapsed rounds to 0.
            blocks = max(1, math.ceil(elapsed_min / block_min))
            credits = blocks * settings.VOICE_AGENT_CREDITS_PER_BLOCK
            if credits > 0:
                from app.services.user_service import consume_transcription_credit
                consume_transcription_credit(owner, amount=float(credits))
        except Exception as e:
            logger.warning(f"[VoiceAPI] credit metering failed for {session_id}: {e}")
        try:
            from app.services import voice_agent_service as va
            va.save_voice_ai_transcript(
                user_id=owner,
                session_id=session_id,
                turns=turns,
                duration_seconds=duration_seconds,
                credits_used=float(credits),
            )
            saved = True
        except Exception as e:
            logger.error(f"[VoiceAPI] failed to save voice_ai transcript {session_id}: {e}")

    redis_client.delete(_session_key(session_id))
    redis_client.delete(_turns_key(session_id))

    return {
        "session_id": session_id,
        "duration_seconds": round(duration_seconds, 1),
        "credits_used": credits,
        "turn_count": len(user_turns),
        "transcript_saved": saved,
    }


def sweep_stale_voice_api_sessions() -> int:
    """End sessions idle past STALE_GRACE_SEC as if the caller had called /end.

    Same mechanism as sweep_stale_live_sessions: scan the prefix, skip anything
    recently active, settle the rest (bill + save + cleanup). Runs on the
    Celery-beat interval alongside the live sweep.
    """
    redis_client = get_redis_client()
    now = time.time()
    ended = 0
    try:
        for key in redis_client.scan_iter(match=f"{SESSION_PREFIX}*", count=100):
            key_s = key.decode() if isinstance(key, bytes) else key
            session_id = key_s.split(SESSION_PREFIX, 1)[-1]
            session = _get_session(session_id)
            if not session:
                continue
            # Zombie self-heal (missing owner) — delete, nothing to settle.
            if not session.get("user_id"):
                redis_client.delete(key_s)
                redis_client.delete(_turns_key(session_id))
                continue
            if session.get("status") != "active":
                continue
            try:
                last_seen = float(session.get("last_seen") or session.get("started_at") or 0)
            except (TypeError, ValueError):
                last_seen = 0
            if last_seen and (now - last_seen) < STALE_GRACE_SEC:
                continue
            try:
                result = end_session(session_id, end_at=last_seen or None)
                ended += 1
                logger.info(f"[VoiceAPISweep] Auto-ended stale session {session_id} "
                            f"(idle {now - last_seen:.0f}s): {result['turn_count']} turns, "
                            f"{result['credits_used']} credits.")
            except Exception as e:
                logger.warning(f"[VoiceAPISweep] failed to end {session_id}: {e}")
    except Exception as e:
        logger.warning(f"[VoiceAPISweep] sweep error: {e}")
    return ended
