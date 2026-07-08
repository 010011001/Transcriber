"""Live transcription service.

Manages live transcription sessions with rolling credit billing:
- Pre-deducts 1 credit on session start
- Monitors elapsed time per credit period
- Sends halfway warnings
- Auto-deducts next credit or auto-stops when depleted
"""
import io
import json
import logging
import math
import os
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple

from app.config import settings
from app.services.redis_service import get_redis_client
from app.services.groq_whisper import GroqWhisperService, is_hallucination
from app.services.exceptions import ProcessingError

logger = logging.getLogger(__name__)

# Redis key prefixes
SESSION_PREFIX = "live:session:"
SEGMENTS_PREFIX = "live:segments:"
ACTIVE_COUNT_KEY = "live:active_count"

# Rolling TTL for active sessions — refreshed on every audio heartbeat chunk.
# As long as audio flows the key stays alive; if no audio arrives for this
# many seconds (app crash, tab closed, network drop) the key expires cleanly.
# MUST comfortably exceed STALE_SESSION_GRACE_SEC + a few sweep cycles so the
# sweep finalizes (saves) a dropped session BEFORE Redis expires it. With a
# 300s grace + 60s sweep interval, 600s gives ~5 sweep cycles of margin — vs
# the old 360s which left only a 60s window a `compose down` could miss.
SESSION_HEARTBEAT_TTL = 600  # 10 min — wide margin so the grace sweep always wins

# Credit rates (minutes per 1 credit)
CREDIT_RATES = {
    "free": 10,
    "basic": 30,
    "pro": 30,
}

# Tier-priority admission for live sessions.
#
# All sessions share the hard cap MAX_LIVE_SESSIONS (set via env, default 10).
# Lower tiers are admitted only up to a fraction of that cap, which reserves
# headroom so a burst of free-trial / basic sessions can't lock Pro users out.
# Pro may always use the full cap. Expressed as a fraction of MAX_LIVE_SESSIONS:
#   pro   → 100%  (e.g. 10/10)
#   basic →  80%  (e.g.  8/10)
#   free  →  60%  (e.g.  6/10)  — applies to free-trial users
_TIER_LIVE_ALLOWANCE_FRACTION = {
    "pro": 1.0,
    "basic": 0.8,
    "free": 0.6,
}


def get_tier_live_allowance(tier: str) -> int:
    """Max concurrent live sessions a given tier may occupy within the hard cap.

    Always at least 1 (so a configured-eligible user is never structurally
    locked out by rounding) and never above MAX_LIVE_SESSIONS.
    """
    cap = settings.MAX_LIVE_SESSIONS
    fraction = _TIER_LIVE_ALLOWANCE_FRACTION.get(tier, 0.6)
    return max(1, min(cap, int(cap * fraction)))


# Shown to a user turned away because the server is at (their tier's) capacity.
LIVE_AT_CAPACITY_MESSAGE = (
    "Live transcription is at capacity right now. Please try again in a few minutes."
)


def _get_user_credit_info(user_id: str) -> Dict[str, Any]:
    """Get user credit info and determine which credit type to use.
    
    Priority: free → basic → pro
    
    Returns:
        Dict with credit_type, minutes_per_credit, available_credits (of that type),
        total_credits (all types).
    """
    from app.services.user_service import get_user_profile
    profile = get_user_profile(user_id)
    
    tier = profile.get("subscription_tier", "free")
    free_credits = float(profile.get("free_credits", 0))
    basic_credits = float(profile.get("basic_credits", 0))
    pro_credits = float(profile.get("pro_credits", 0))
    
    # Check trial status for free tier
    has_trial = False
    if tier == "free":
        trial_ends = profile.get("trial_ends_at")
        if trial_ends:
            from datetime import datetime, timezone
            try:
                trial_end_dt = datetime.fromisoformat(str(trial_ends).replace("Z", "+00:00"))
                has_trial = trial_end_dt > datetime.now(timezone.utc)
            except (ValueError, TypeError):
                pass
    
    # Free tier without trial cannot use live transcription.
    # Centralized in app.services.access_control so the policy matches the
    # /api/live/preflight route's gate (single source of truth).
    from app.services.access_control import can_access, Service
    can_use_live = can_access(profile, Service.LIVE_TRANSCRIPTION)
    
    # Determine credit type to use (priority: free → basic → pro)
    if free_credits >= 1:
        credit_type = "free"
        available = free_credits
    elif basic_credits >= 1:
        credit_type = "basic"
        available = basic_credits
    elif pro_credits >= 1:
        credit_type = "pro"
        available = pro_credits
    else:
        credit_type = "free" if tier == "free" else tier
        available = 0
    
    total = free_credits + basic_credits + pro_credits
    
    return {
        "credit_type": credit_type,
        "minutes_per_credit": CREDIT_RATES.get(credit_type, 10),
        "available_credits": available,
        "total_credits": total,
        "tier": tier,
        "can_use_live": can_use_live,
        "free_credits": free_credits,
        "basic_credits": basic_credits,
        "pro_credits": pro_credits,
    }


def deduct_single_credit(user_id: str) -> Dict[str, Any]:
    """Deduct exactly 1 credit from the user.

    Priority (2026-07-05 policy): live billing is PAID-ONLY — pro → basic.
    Free daily credits are reserved for file/URL transcription. The one
    exception is an active free trial (no paid pools exist): trial users
    keep the old free → pro → basic order so the trial stays usable.

    Returns:
        Dict with credit_type, minutes_per_credit, credits_remaining (total).

    Raises:
        ValueError: If no usable credits available.
    """
    from app.services.user_service import get_user_profile, update_user_profile, has_active_trial
    
    redis_client = get_redis_client()
    lock_key = f"lock:user_credits:{user_id}"
    
    # Acquire lock
    lock_acquired = False
    for _ in range(50):
        if redis_client.set(lock_key, "1", nx=True, ex=10):
            lock_acquired = True
            break
        time.sleep(0.1)
    
    if not lock_acquired:
        raise ProcessingError("Could not acquire credit lock. System busy.")
    
    try:
        profile = get_user_profile(user_id)
        free = float(profile.get("free_credits", 0))
        basic = float(profile.get("basic_credits", 0))
        pro = float(profile.get("pro_credits", 0))
        
        update_data = {}
        credit_type = None

        # Free pool only usable while an active trial (paid users never
        # burn free credits on live — those are for file/URL transcription).
        if has_active_trial(profile) and free >= 1:
            free -= 1
            update_data["free_credits"] = free
            credit_type = "free"
        elif pro >= 1:
            pro -= 1
            update_data["pro_credits"] = pro
            credit_type = "pro"
        elif basic >= 1:
            basic -= 1
            update_data["basic_credits"] = basic
            credit_type = "basic"
        else:
            raise ValueError("No credits available. Please purchase more credits.")
        
        update_user_profile(user_id, update_data)

        # Recalculate tier based on remaining paid pools
        from app.services.user_service import recalculate_subscription_tier
        recalculate_subscription_tier(user_id, {
            "pro_credits": pro,
            "basic_credits": basic,
            "subscription_tier": profile.get("subscription_tier", "free"),
        })

        remaining = free + basic + pro
        return {
            "credit_type": credit_type,
            "minutes_per_credit": CREDIT_RATES.get(credit_type, 10),
            "credits_remaining": remaining,
        }
    finally:
        try:
            redis_client.delete(lock_key)
        except Exception:
            pass


AI_SURCHARGE_MODES = ("interview", "sales", "discovery", "translator")


def deduct_ai_mode_surcharge(user_id: str) -> Dict[str, Any]:
    """Flat AI surcharge for coach/translator live modes (Part of the AI-mode
    billing layer): waived while the user still has free credits; otherwise
    LIVE_AI_MODE_CREDIT_COST is deducted from pro then basic.

    Returns {"charged": float, "pool": "pro"|"basic"|""} — charged==0 means
    waived (free pool covers it). Raises ValueError if a charge is due but no
    paid pool can cover it.
    """
    from app.services.user_service import get_user_profile, update_user_profile

    cost = float(settings.LIVE_AI_MODE_CREDIT_COST)
    if cost <= 0:
        return {"charged": 0.0, "pool": ""}

    redis_client = get_redis_client()
    lock_key = f"lock:user_credits:{user_id}"
    lock_acquired = False
    for _ in range(50):
        if redis_client.set(lock_key, "1", nx=True, ex=10):
            lock_acquired = True
            break
        time.sleep(0.1)
    if not lock_acquired:
        raise ProcessingError("Could not acquire credit lock. System busy.")

    try:
        profile = get_user_profile(user_id)
        free = float(profile.get("free_credits", 0))
        basic = float(profile.get("basic_credits", 0))
        pro = float(profile.get("pro_credits", 0))

        # Free pool first: while the user still has free credit, the AI mode
        # rides on it — no extra charge.
        if free >= 1:
            return {"charged": 0.0, "pool": ""}

        if pro >= cost:
            update_user_profile(user_id, {"pro_credits": pro - cost})
            return {"charged": cost, "pool": "pro"}
        if basic >= cost:
            update_user_profile(user_id, {"basic_credits": basic - cost})
            return {"charged": cost, "pool": "basic"}
        raise ValueError(
            f"AI-assisted live modes cost {cost} extra credit per session once "
            f"free credits run out. Please purchase more credits."
        )
    finally:
        try:
            redis_client.delete(lock_key)
        except Exception:
            pass


def refund_ai_mode_surcharge(user_id: str, amount: float, pool: str) -> None:
    """Refund a previously charged AI-mode surcharge (empty/aborted session)."""
    if amount <= 0 or pool not in ("pro", "basic"):
        return
    from app.services.user_service import get_user_profile, update_user_profile
    try:
        profile = get_user_profile(user_id)
        field = f"{pool}_credits"
        update_user_profile(user_id, {field: float(profile.get(field, 0)) + amount})
        logger.info(f"[LiveService] Refunded AI surcharge {amount} {pool} to user {user_id}")
    except Exception as e:
        logger.warning(f"[LiveService] AI surcharge refund failed: {e}")


def refund_single_credit(user_id: str, credit_type: str) -> None:
    """Refund 1 credit back to the user (e.g., session cancelled within 10s)."""
    from app.services.user_service import get_user_profile, update_user_profile
    
    profile = get_user_profile(user_id)
    field = f"{credit_type}_credits"
    current = float(profile.get(field, 0))
    update_user_profile(user_id, {field: current + 1})
    logger.info(f"[LiveService] Refunded 1 {credit_type} credit to user {user_id}")


# ── Session Management ─────────────────────────────────────────────────

def get_active_session_count() -> int:
    """Return current number of active live sessions.

    Counts actual `recording`/`stopping` session keys rather than trusting the
    incr/decr counter (which can drift out of sync if a handler dies mid-update,
    leaving a phantom 'active session on another device' block or the opposite).
    Authoritative + cheap at our scale (MAX_LIVE_SESSIONS is small).
    """
    redis_client = get_redis_client()
    n = 0
    try:
        for key in redis_client.scan_iter(match=f"{SESSION_PREFIX}*", count=100):
            key_str = key.decode() if isinstance(key, bytes) else key
            sid = key_str.split(SESSION_PREFIX, 1)[-1]
            s = get_session(sid)
            if s and s.get("status") in ("recording", "stopping"):
                n += 1
    except Exception:
        # Fall back to the counter if a scan hiccups.
        count = redis_client.get(ACTIVE_COUNT_KEY)
        return int(count) if count else 0
    return n


def get_user_active_session(user_id: str) -> Optional[str]:
    """Return session_id if user already has an active live session, else None.

    Uses get_session() to read each session so byte/string Redis decoding is
    handled in ONE place (works whether or not decode_responses is set).
    """
    redis_client = get_redis_client()
    for key in redis_client.scan_iter(match=f"{SESSION_PREFIX}*", count=100):
        key_str = key.decode() if isinstance(key, bytes) else key
        sid = key_str.split(SESSION_PREFIX, 1)[-1]
        session = get_session(sid)
        if not session:
            continue
        if session.get("user_id") == user_id and session.get("status") == "recording":
            return sid
    return None


def can_start_session() -> bool:
    """Check if we have capacity for a new live session."""
    return get_active_session_count() < settings.MAX_LIVE_SESSIONS


def create_session(
    user_id: str,
    coach_mode: str = "off",
    coach_profile_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a new live transcription session.

    1. Validates credits ≥ 1
    2. Checks capacity
    3. Pre-deducts 1 credit
    4. Creates Redis session

    Returns:
        Session info dict with session_id, credit_type, minutes_per_credit, etc.

    Raises:
        ValueError: If insufficient credits or capacity.
    """
    # Resolve tier first — capacity admission is tier-aware (Pro > Basic > Free).
    credit_info = _get_user_credit_info(user_id)

    # Tier-priority capacity check. Each tier may occupy only up to its
    # allowance within the hard cap, reserving headroom for higher tiers.
    active = get_active_session_count()
    allowance = get_tier_live_allowance(credit_info["tier"])
    if active >= allowance:
        raise ValueError(LIVE_AT_CAPACITY_MESSAGE)

    # NEW: block duplicate sessions for same user
    existing_session = get_user_active_session(user_id)
    if existing_session:
        raise ValueError(
            "You already have an active live session on another device. "
            "Please stop that session before starting a new one."
        )

    # Check credits
    if not credit_info["can_use_live"]:
        raise ValueError(
            "Live transcription is available for trial, Basic, and Pro users. "
            "Please upgrade your plan."
        )
    
    if credit_info["total_credits"] < 1:
        raise ValueError(
            "No credits available. Please purchase more credits to start a live session."
        )
    
    # Pre-deduct 1 credit
    deduction = deduct_single_credit(user_id)

    # AI-mode surcharge (interview/sales/discovery/translator): rides free
    # credits while they last, then a flat extra charge from paid pools.
    # Charged ON TOP of the base duration billing; refunded on empty/abort.
    ai_surcharge = 0.0
    ai_surcharge_pool = ""
    if (coach_mode or "off") in AI_SURCHARGE_MODES:
        try:
            surcharge = deduct_ai_mode_surcharge(user_id)
            ai_surcharge = float(surcharge["charged"])
            ai_surcharge_pool = surcharge["pool"]
        except ValueError:
            # Can't afford the surcharge — roll back the base credit and bail.
            refund_single_credit(user_id, deduction["credit_type"])
            raise

    session_id = str(uuid.uuid4())
    now = time.time()
    
    redis_client = get_redis_client()
    session_key = f"{SESSION_PREFIX}{session_id}"
    
    session_data = {
        "user_id": user_id,
        "status": "recording",
        "started_at": str(now),
        "last_seen": str(now),
        "credit_type": deduction["credit_type"],
        "minutes_per_credit": str(deduction["minutes_per_credit"]),
        "credits_consumed": "1",
        "current_credit_started_at": str(now),
        "warned_halfway": "false",
        "source_name": "Live session",
        "chunk_count": "0",
        # AI coach configuration (optional, default off).
        # Stored in Redis so the WebSocket handler can read it back
        # even if the start message fields drift. Always string-encoded
        # because Redis hash values are bytes/strings.
        "coach_mode": str(coach_mode or "off"),
        "coach_profile_id": str(coach_profile_id) if coach_profile_id else "",
        # AI-mode surcharge bookkeeping (for refund on empty/abort).
        "ai_surcharge": str(ai_surcharge),
        "ai_surcharge_pool": ai_surcharge_pool,
    }
    
    redis_client.hset(session_key, mapping=session_data)
    # Rolling TTL: the WebSocket audio loop refreshes this every ~60 s via
    # refresh_session_ttl(). If no audio arrives for SESSION_HEARTBEAT_TTL
    # seconds the key expires automatically (crash / abandoned session).
    # Normal sessions are deleted immediately on finalize/abort, so this
    # TTL is purely a safety net for truly stuck / dead sessions.
    redis_client.expire(session_key, SESSION_HEARTBEAT_TTL)

    # Increment active session count
    redis_client.incr(ACTIVE_COUNT_KEY)
    redis_client.expire(ACTIVE_COUNT_KEY, SESSION_HEARTBEAT_TTL)
    
    logger.info(
        f"[LiveService] Session {session_id} created for user {user_id}. "
        f"Credit: 1 {deduction['credit_type']} ({deduction['minutes_per_credit']} min). "
        f"Remaining: {deduction['credits_remaining']}"
    )
    
    return {
        "session_id": session_id,
        "credit_type": deduction["credit_type"],
        "minutes_per_credit": deduction["minutes_per_credit"],
        "credits_remaining": deduction["credits_remaining"],
        "credits_consumed": 1,
    }


def resume_session(session_id: str, user_id: str) -> Optional[Dict[str, Any]]:
    """Re-attach to an EXISTING live session after a WS drop — NO side effects.

    Unlike create_session this does NOT deduct a credit, does NOT increment the
    active-session count, and does NOT mint a new id. It only validates that the
    session is genuinely resumable and hands back the same shape create_session
    returns, so the WS handler can keep appending to the same transcript.

    Returns the session-info dict on success, or None if the session can't be
    resumed (missing/expired, not owned by this user, or already finalized) — the
    caller then falls back to a fresh create_session so the user keeps recording.
    """
    session = get_session(session_id)
    if not session:
        return None  # expired / never existed
    if session.get("user_id") != user_id:
        logger.warning(f"[LiveService] resume DENIED: {session_id} not owned by {user_id}")
        return None  # ownership guard — can't resume someone else's session
    if session.get("status") not in ("recording", "stopping"):
        return None  # already finalized/aborted

    # Re-arm the rolling TTLs so the reattached session + its segments stay alive.
    redis_client = get_redis_client()
    redis_client.expire(f"{SESSION_PREFIX}{session_id}", SESSION_HEARTBEAT_TTL)
    redis_client.expire(f"{SEGMENTS_PREFIX}{session_id}", SESSION_HEARTBEAT_TTL)
    # If the previous handler had marked it 'stopping' (mid-teardown), flip it
    # back to 'recording' since the user is actively continuing.
    if session.get("status") == "stopping":
        redis_client.hset(f"{SESSION_PREFIX}{session_id}", "status", "recording")

    logger.info(f"[LiveService] Session {session_id} RESUMED for user {user_id} "
                f"(no new credit/slot).")

    # Credits remaining is informational for the client; compute live.
    try:
        credits_remaining = _get_user_credit_info(user_id).get("total_credits", 0)
    except Exception:
        credits_remaining = 0

    return {
        "session_id": session_id,
        "credit_type": session.get("credit_type", "free"),
        "minutes_per_credit": int(session.get("minutes_per_credit", 0) or 0),
        "credits_remaining": credits_remaining,
        "credits_consumed": int(session.get("credits_consumed", 1) or 1),
        "started_at": float(session.get("started_at", 0) or 0),
        "coach_mode": session.get("coach_mode") or "off",
        "coach_profile_id": session.get("coach_profile_id") or None,
        "resumed": True,
    }


OWNER_PREFIX = "live:owner:"


def set_session_owner(session_id: str, nonce: str) -> None:
    """Record which WebSocket connection currently owns this session.

    Used for reconnect handover: when a client reconnects (resume), the new
    handler calls this with its own nonce, so the OLD handler's cleanup can
    detect it's no longer the owner and skip finalizing the live session.
    """
    try:
        redis_client = get_redis_client()
        key = f"{OWNER_PREFIX}{session_id}"
        redis_client.set(key, nonce)
        redis_client.expire(key, SESSION_HEARTBEAT_TTL)
    except Exception as e:
        logger.warning(f"[LiveService] set_session_owner failed for {session_id}: {e}")


def is_session_owner(session_id: str, nonce: str) -> bool:
    """True if `nonce` is the CURRENT owner of the session.

    If the owner key is missing (e.g. never set, or already cleaned up), we
    default to True so existing/non-reconnect flows finalize normally — the
    guard only suppresses finalize when a DIFFERENT connection has taken over.
    """
    try:
        redis_client = get_redis_client()
        current = redis_client.get(f"{OWNER_PREFIX}{session_id}")
        if current is None:
            return True
        current = current.decode() if isinstance(current, bytes) else current
        return current == nonce
    except Exception:
        return True  # fail-open: never block a legitimate finalize on a Redis hiccup


def clear_session_owner(session_id: str) -> None:
    """Remove the owner key (called when the session is truly finalized/aborted)."""
    try:
        get_redis_client().delete(f"{OWNER_PREFIX}{session_id}")
    except Exception:
        pass


def get_session(session_id: str) -> Optional[Dict[str, str]]:
    """Get session data from Redis."""
    redis_client = get_redis_client()
    raw = redis_client.hgetall(f"{SESSION_PREFIX}{session_id}")
    if not raw:
        return None
    return {
        k.decode() if isinstance(k, bytes) else k:
        v.decode() if isinstance(v, bytes) else v
        for k, v in raw.items()
    }


def refresh_session_ttl(session_id: str) -> None:
    """Refresh the Redis TTL for an active session (rolling heartbeat).

    Called from the WebSocket audio loop every ~60 seconds to keep the
    session key alive for arbitrarily long recordings.

    IMPORTANT: this MUST early-return if the session key no longer exists.
    `HSET` on a missing key RE-CREATES it — so a heartbeat that fires (via
    run_in_executor) just after the session was finalized/deleted would
    resurrect a ZOMBIE hash containing only `last_seen` (no status/user_id).
    Those zombies linger forever and pollute Redis / active-session counts.
    The existence check makes the heartbeat a true no-op on a dead session.
    """
    key = f"{SESSION_PREFIX}{session_id}"
    try:
        redis_client = get_redis_client()
        if not redis_client.exists(key):
            return  # session is gone — do NOT resurrect it via hset
        # Stamp last activity so the stale-session sweep can tell a freshly
        # dropped session (resume still possible) from an abandoned one.
        redis_client.hset(key, "last_seen", str(time.time()))
        redis_client.expire(key, SESSION_HEARTBEAT_TTL)
        redis_client.expire(f"{SEGMENTS_PREFIX}{session_id}", SESSION_HEARTBEAT_TTL)
    except Exception:
        pass


def check_credit_timer(session_id: str, user_id: str) -> Optional[Dict[str, Any]]:
    """Check if we need to warn about credits or deduct the next one.
    
    Called after each chunk is processed.
    
    Returns:
        None if no action needed, or a dict with:
        - type: "credit_warning" | "credit_consumed" | "credit_depleted"
        - message, credits_remaining, minutes_remaining, etc.
    """
    session = get_session(session_id)
    if not session or session.get("status") != "recording":
        return None
    
    now = time.time()
    credit_started = float(session["current_credit_started_at"])
    minutes_per_credit = int(session["minutes_per_credit"])
    credit_type = session["credit_type"]
    warned = session.get("warned_halfway") == "true"
    
    elapsed_in_credit = (now - credit_started) / 60.0  # minutes
    remaining_in_credit = minutes_per_credit - elapsed_in_credit
    halfway = minutes_per_credit / 2.0
    
    redis_client = get_redis_client()
    session_key = f"{SESSION_PREFIX}{session_id}"
    
    # Check: credit period fully used up
    if remaining_in_credit <= 0:
        # Try to deduct next credit
        try:
            deduction = deduct_single_credit(user_id)
            credits_consumed = int(session.get("credits_consumed", 1)) + 1
            
            # Determine new credit type/rate (might change if free ran out)
            new_credit_type = deduction["credit_type"]
            new_minutes = deduction["minutes_per_credit"]
            
            redis_client.hset(session_key, mapping={
                "credits_consumed": str(credits_consumed),
                "current_credit_started_at": str(now),
                "warned_halfway": "false",
                "credit_type": new_credit_type,
                "minutes_per_credit": str(new_minutes),
            })
            
            logger.info(
                f"[LiveService] Session {session_id}: auto-deducted credit #{credits_consumed} "
                f"({new_credit_type}, {new_minutes} min)"
            )
            
            return {
                "type": "credit_consumed",
                "credits_used": credits_consumed,
                "credits_remaining": deduction["credits_remaining"],
                "next_credit_minutes": new_minutes,
                "credit_type": new_credit_type,
            }
        except ValueError:
            # No credits left — session must stop
            logger.info(f"[LiveService] Session {session_id}: credits depleted, must stop")
            return {
                "type": "credit_depleted",
                "message": "No credits remaining. Session will be saved automatically.",
            }
    
    # Check: halfway warning
    if not warned and elapsed_in_credit >= halfway:
        redis_client.hset(session_key, "warned_halfway", "true")
        
        # Check remaining credits
        credit_info = _get_user_credit_info(user_id)
        remaining_credits = credit_info["total_credits"]
        
        mins_remaining = int(remaining_in_credit)
        
        if remaining_credits < 1:
            msg = (
                f"{mins_remaining} minutes remaining. No credits left after this. "
                f"Session will end automatically. Add credits to continue."
            )
            return {
                "type": "credit_warning",
                "message": msg,
                "minutes_remaining": mins_remaining,
                "credits_remaining": remaining_credits,
            }
    
    return None


# ── Audio Processing ──────────────────────────────────────────────────

def convert_webm_to_wav(webm_bytes: bytes) -> bytes:
    """Convert WebM/Opus audio to 16kHz mono WAV using ffmpeg.
    
    Uses temp file for input because WebM chunks from MediaRecorder
    may have partial container headers that pipe:0 can't handle.
    """
    import tempfile
    tmp_in = None
    try:
        # Write WebM to a temp file so ffmpeg can seek/parse the container
        tmp_in = tempfile.NamedTemporaryFile(suffix=".webm", delete=False)
        tmp_in.write(webm_bytes)
        tmp_in.close()
        
        process = subprocess.Popen(
            [
                "ffmpeg", "-y", "-i", tmp_in.name,
                "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                "-f", "wav", "pipe:1",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        wav_data, stderr = process.communicate(timeout=15)
        
        if process.returncode != 0:
            # Extract just the actual error line from stderr (skip version banner)
            stderr_text = stderr.decode("utf-8", errors="replace")
            error_lines = [l for l in stderr_text.strip().split("\n") if l.strip() and not l.strip().startswith(("ffmpeg version", "built with", "configuration:", "lib", "  "))]
            error_msg = error_lines[-1] if error_lines else "Unknown ffmpeg error"
            logger.error(f"[LiveService] ffmpeg conversion failed: {error_msg}")
            raise ProcessingError(f"Audio conversion failed: {error_msg}")
        
        if len(wav_data) < 100:
            raise ProcessingError("Audio conversion produced empty output")
        
        return wav_data
    except subprocess.TimeoutExpired:
        if 'process' in dir():
            process.kill()
        raise ProcessingError("Audio conversion timed out")
    finally:
        if tmp_in:
            try:
                Path(tmp_in.name).unlink(missing_ok=True)
            except Exception:
                pass


def is_silent_chunk(wav_data: bytes, rms_threshold: float = -45.0) -> bool:
    """
    Returns True if the audio chunk is below the RMS threshold (silence).
    Uses ffmpeg volumedetect to measure mean volume.
    Returns False (not silent) if detection fails — fail open to avoid dropping real audio.
    """
    try:
        import subprocess
        import tempfile
        import re

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(wav_data)
            tmp_path = f.name

        result = subprocess.run(
            [
                "ffmpeg", "-i", tmp_path,
                "-af", "volumedetect",
                "-f", "null", "-"
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )

        # volumedetect writes to stderr
        output = result.stderr
        match = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", output)

        try:
            import os
            os.unlink(tmp_path)
        except Exception:
            pass

        if match:
            mean_db = float(match.group(1))
            logger.debug(f"Chunk mean volume: {mean_db:.1f} dB (threshold: {rms_threshold} dB)")
            return mean_db < rms_threshold

        return False  # Can't detect — assume not silent

    except Exception as e:
        logger.warning(f"Silence detection failed: {e}")
        return False  # Fail open



def process_chunk(session_id: str, audio_bytes: bytes) -> Dict[str, Any]:
    """Process a single audio chunk: convert → transcribe → store segments.
    
    Returns:
        Dict with text, segments, elapsed_seconds.
    """
    session = get_session(session_id)
    if not session:
        raise ProcessingError("Session not found")
    if session.get("status") != "recording":
        raise ProcessingError("Session is not recording")
    
    started_at = float(session["started_at"])
    chunk_count = int(session.get("chunk_count", 0))
    
    # Check max duration
    elapsed = time.time() - started_at
    if elapsed > settings.LIVE_MAX_DURATION_SEC:
        raise ProcessingError("Maximum session duration reached")
    
    # Convert WebM → WAV
    wav_data = convert_webm_to_wav(audio_bytes)
    
    # Skip silent chunks to prevent Whisper hallucination
    if is_silent_chunk(wav_data):
        logger.info(f"[LiveWS] Skipping silent chunk for session {session_id}")
        return {"text": "", "segments": [], "elapsed_seconds": elapsed, "silent": True}
    
    # Write to temp file for Groq (it needs a file path)
    tmp_dir = settings.UPLOAD_DIR / "live_chunks"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    chunk_file = tmp_dir / f"{session_id}_chunk_{chunk_count}.wav"
    
    try:
        chunk_file.write_bytes(wav_data)
        
        # Calculate time offset for segment timestamps
        time_offset = chunk_count * settings.LIVE_CHUNK_DURATION_SEC
        
        # Build context prompt from previous chunk for continuity
        context_prompt = session.get("last_text") or None

        # Transcribe via Groq
        whisper = GroqWhisperService()
        segments = whisper.transcribe_audio(
            str(chunk_file),
            time_offset=time_offset,
            context_prompt=context_prompt,
            skip_lyrics_retry=True,
        )
        
        # Store segments in Redis
        redis_client = get_redis_client()
        segments_key = f"{SEGMENTS_PREFIX}{session_id}"
        
        sentence_segments = expand_segments_to_sentences(segments) if segments else []

        if sentence_segments:
            for seg in sentence_segments:
                redis_client.rpush(segments_key, json.dumps(seg))
            redis_client.expire(segments_key, settings.LIVE_MAX_DURATION_SEC + 300)

        text = " ".join(s["text"] for s in sentence_segments) if sentence_segments else ""

        # Update chunk count and store last text for Whisper context
        last_text = text[-200:] if text else ""  # last 200 chars as context
        redis_client.hset(
            f"{SESSION_PREFIX}{session_id}",
            mapping={
                "chunk_count": str(chunk_count + 1),
                "last_text": last_text,
            },
        )
        
        return {
            "text": text,
            "segments": sentence_segments,
            "elapsed_seconds": round(elapsed, 1),
        }
    finally:
        # Clean up temp file
        try:
            chunk_file.unlink(missing_ok=True)
        except Exception:
            pass


def get_all_segments(session_id: str) -> List[Dict]:
    """Get all accumulated segments for a session."""
    redis_client = get_redis_client()
    raw_segments = redis_client.lrange(f"{SEGMENTS_PREFIX}{session_id}", 0, -1)
    segments = []
    for raw in raw_segments:
        seg_str = raw.decode() if isinstance(raw, bytes) else raw
        segments.append(json.loads(seg_str))
    return segments


def persist_segment(session_id: str, seg: Dict) -> None:
    """Append ONE finalized segment to Redis immediately (durable write).

    Called from the live WS handler's on_final as each segment is produced, so
    a dropped/crashed connection never loses transcript that was already spoken
    (previously segments lived only in the handler's in-memory list and were
    flushed to Redis at finalize). Refreshes the rolling TTL like the heartbeat.
    Best-effort: a Redis hiccup must never break the live stream.
    """
    try:
        redis_client = get_redis_client()
        key = f"{SEGMENTS_PREFIX}{session_id}"
        redis_client.rpush(key, json.dumps(seg))
        redis_client.expire(key, SESSION_HEARTBEAT_TTL)
    except Exception as e:
        logger.warning(f"[LiveService] persist_segment failed for {session_id}: {e}")


# Split on sentence-ending punctuation (keep delimiter on prior part)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")


def expand_segments_to_sentences(segments: List[Dict]) -> List[Dict]:
    """Split Whisper phrase segments into one row per sentence with interpolated times.

    Live transcripts are speaker-free; each row only carries start/end/text.
    """
    result: List[Dict] = []

    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text or is_hallucination(text):
            continue

        start = float(seg.get("start", 0))
        end = float(seg.get("end", start))
        if end <= start:
            word_count = max(1, len(text.split()))
            end = start + word_count * 0.35

        parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(text) if p.strip()]
        if len(parts) <= 1:
            result.append({"start": round(start, 2), "end": round(end, 2), "text": text})
            continue

        total_chars = sum(len(p) for p in parts) or 1
        duration = max(0.1, end - start)
        cursor = start
        for i, part in enumerate(parts):
            if is_hallucination(part):
                continue
            share = len(part) / total_chars
            part_end = end if i == len(parts) - 1 else cursor + duration * share
            result.append({
                "start": round(cursor, 2),
                "end": round(part_end, 2),
                "text": part,
            })
            cursor = part_end

    return result


def clean_live_segments(segments: List[Dict]) -> List[Dict]:
    """Filter hallucinations, sort by time, expand to one segment per sentence.

    Speaker is intentionally NOT propagated — live sessions no longer run
    diarization.
    """
    filtered: List[Dict] = []
    for s in segments:
        text = (s.get("text") or "").strip()
        if not text or is_hallucination(text):
            continue
        filtered.append({
            "start": float(s.get("start", 0)),
            "end": float(s.get("end", 0)),
            "text": text,
        })

    if not filtered:
        return []

    filtered.sort(key=lambda x: x["start"])

    for i in range(1, len(filtered)):
        if filtered[i]["start"] < filtered[i - 1]["start"]:
            filtered[i]["start"] = filtered[i - 1]["end"]

    sentences = expand_segments_to_sentences(filtered)
    sentences.sort(key=lambda x: x["start"])
    return sentences


# ── Stale-session sweep (grace-window finalizer) ──────────────────────

# How long after the last heartbeat we keep a dropped session resumable before
# the sweep finalizes (saves) it. MUST stay well below SESSION_HEARTBEAT_TTL
# (600s) — with the 60s sweep interval, the invariant is GRACE + (2 * 60) < TTL
# — so the sweep saves the session BEFORE Redis expires it (otherwise the
# transcript would be lost, as happened on a `compose down`).
# Env-tunable; default 240s = the UX contract: <=2 min the UI offers Resume,
# 2-4 min it offers "save & start new", past ~4 min the sweep auto-saves.
STALE_SESSION_GRACE_SEC = int(os.getenv("LIVE_STALE_GRACE_SEC", "240"))


def sweep_stale_live_sessions() -> int:
    """Finalize live sessions that dropped and were never resumed.

    On an unexpected disconnect the WS handler leaves the session alive
    (status='recording') so a reconnect can resume it. If no reconnect comes
    within STALE_SESSION_GRACE_SEC of the last heartbeat, this sweep finalizes
    the session so the transcript is saved to the DB instead of silently
    expiring from Redis. Returns the number of sessions finalized.

    Intended to run on a short Celery-beat interval (~60s).
    """
    redis_client = get_redis_client()
    now = time.time()
    finalized = 0
    try:
        for key in redis_client.scan_iter(match=f"{SESSION_PREFIX}*", count=100):
            key_s = key.decode() if isinstance(key, bytes) else key
            session_id = key_s.split(SESSION_PREFIX, 1)[-1]
            session = get_session(session_id)
            if not session:
                continue
            # Self-heal: a session hash missing status OR user_id is a ZOMBIE
            # (e.g. resurrected by a stray heartbeat hset). It can never be
            # finalized and just pollutes Redis/active counts — delete it.
            if not session.get("status") or not session.get("user_id"):
                redis_client.delete(key_s)
                redis_client.delete(f"{SEGMENTS_PREFIX}{session_id}")
                clear_session_owner(session_id)
                logger.info(f"[LiveSweep] Deleted zombie session key {session_id} "
                            f"(missing status/user_id).")
                continue
            if session.get("status") not in ("recording", "stopping"):
                continue
            try:
                last_seen = float(session.get("last_seen") or session.get("started_at") or 0)
            except (TypeError, ValueError):
                last_seen = 0
            if last_seen and (now - last_seen) < STALE_SESSION_GRACE_SEC:
                continue  # still within the reconnect grace window — leave it

            # Past grace and nobody reconnected → finalize (save) the session.
            try:
                result = finalize_session(session_id)
                finalized += 1
                logger.info(f"[LiveSweep] Finalized stale session {session_id} "
                            f"(idle {now - last_seen:.0f}s): {result.get('segment_count', 0)} segments.")
            except Exception as e:
                logger.warning(f"[LiveSweep] Failed to finalize stale session {session_id}: {e}")
    except Exception as e:
        logger.warning(f"[LiveSweep] sweep error: {e}")
    return finalized


# ── Session Finalization ──────────────────────────────────────────────

def finalize_session(session_id: str) -> Dict[str, Any]:
    """Finalize a live session: stitch transcript, save to DB, cleanup.

    Returns:
        Dict with task_id, duration_seconds, credits_used, transcript.
    """
    session = get_session(session_id)
    if not session:
        raise ProcessingError("Session not found")
    
    user_id = session["user_id"]
    started_at = float(session["started_at"])
    duration_seconds = time.time() - started_at
    credits_consumed = int(session.get("credits_consumed", 1))
    credit_type = session.get("credit_type", "free")
    # Read coach_mode before Redis key is cleaned up; default "off" if missing.
    coach_mode = session.get("coach_mode") or "off"
    # Read persisted interview Q&A pairs (empty for non-interview sessions).
    from app.services import coach_service
    coach_qa = coach_service.get_session_qa(session_id) if coach_mode == "interview" else []
    
    redis_client = get_redis_client()
    session_key = f"{SESSION_PREFIX}{session_id}"
    
    # Mark as stopping
    redis_client.hset(session_key, "status", "stopping")
    
    # Gather, filter hallucinations, merge into paragraph segments
    raw_segments = get_all_segments(session_id)
    segments = clean_live_segments(raw_segments)
    
    if not segments:
        logger.info(f"[LiveService] Session {session_id} finalized but is EMPTY. Refunding {credits_consumed} {credit_type} credits.")
        # Refund consumed credits
        for _ in range(credits_consumed):
            refund_single_credit(user_id, credit_type)
        # Refund the AI-mode surcharge too, if one was charged.
        refund_ai_mode_surcharge(
            user_id,
            float(session.get("ai_surcharge", 0) or 0),
            session.get("ai_surcharge_pool", ""),
        )

        # Cleanup Redis
        redis_client.delete(session_key)
        redis_client.delete(f"{SEGMENTS_PREFIX}{session_id}")
        clear_session_owner(session_id)
        coach_service.clear_session_qa(session_id)

        # Decrement active count
        count = redis_client.decr(ACTIVE_COUNT_KEY)
        if count and int(count) < 0:
            redis_client.set(ACTIVE_COUNT_KEY, "0")

        return {
            "task_id": session_id,
            "duration_seconds": round(duration_seconds, 1),
            "credits_used": 0,
            "segment_count": 0,
        }
    
    # One timestamp per sentence (single line each) - used for detection
    plain_transcript = "\n".join(
        f"[{_format_timestamp(s['start'])}] {s['text']}"
        for s in segments
    )

    # We store the actual segments as JSON to retain timestamp info
    import json
    transcript_text = json.dumps(segments)

    content_type = "generic"
    content_type_confidence = 0.0
    from app.services.synthesis_service import (
        detect_content_type,
        transcript_text_for_detection,
    )

    plain_text = transcript_text_for_detection(plain_transcript)
    detection = detect_content_type(plain_text)
    content_type = detection.get("type", "generic")
    content_type_confidence = float(detection.get("confidence", 0.0))
    logger.info(
        f"[LiveService] Content type for session {session_id}: "
        f"{content_type} ({content_type_confidence:.2f})"
    )

    # Save to Supabase
    task_id = save_live_transcription(
        user_id=user_id,
        session_id=session_id,
        transcript=transcript_text,
        segments=segments,
        duration_seconds=duration_seconds,
        credits_used=credits_consumed,
        source_name=session.get("source_name", "Live session"),
        content_type=content_type,
        content_type_confidence=content_type_confidence,
        coach_mode=coach_mode,
        coach_qa=coach_qa,
    )

    # Cleanup Redis
    redis_client.delete(session_key)
    redis_client.delete(f"{SEGMENTS_PREFIX}{session_id}")
    clear_session_owner(session_id)
    coach_service.clear_session_qa(session_id)

    # Decrement active count
    count = redis_client.decr(ACTIVE_COUNT_KEY)
    if count and int(count) < 0:
        redis_client.set(ACTIVE_COUNT_KEY, "0")
    
    logger.info(
        f"[LiveService] Session {session_id} finalized. "
        f"Duration: {duration_seconds:.0f}s, Credits: {credits_consumed}, "
        f"Segments: {len(segments)}, Task: {task_id}"
    )
    
    return {
        "task_id": task_id,
        "duration_seconds": round(duration_seconds, 1),
        "credits_used": credits_consumed,
        "segment_count": len(segments),
    }


def abort_session(session_id: str) -> None:
    """Abort a session and refund the pre-deducted credit.
    
    Used when user cancels within the first few seconds.
    """
    session = get_session(session_id)
    if not session:
        return
    
    user_id = session["user_id"]
    credit_type = session.get("credit_type", "free")
    credits_consumed = int(session.get("credits_consumed", 1))
    
    redis_client = get_redis_client()
    
    # Only refund if exactly 1 credit was consumed (just started)
    if credits_consumed == 1:
        refund_single_credit(user_id, credit_type)
    # Refund the AI-mode surcharge too, if one was charged.
    refund_ai_mode_surcharge(
        user_id,
        float(session.get("ai_surcharge", 0) or 0),
        session.get("ai_surcharge_pool", ""),
    )

    # Cleanup
    redis_client.delete(f"{SESSION_PREFIX}{session_id}")
    redis_client.delete(f"{SEGMENTS_PREFIX}{session_id}")
    clear_session_owner(session_id)
    from app.services import coach_service
    coach_service.clear_session_qa(session_id)

    count = redis_client.decr(ACTIVE_COUNT_KEY)
    if count and int(count) < 0:
        redis_client.set(ACTIVE_COUNT_KEY, "0")
    
    logger.info(f"[LiveService] Session {session_id} aborted. Credit refunded.")


def save_live_transcription(
    user_id: str,
    session_id: str,
    transcript: str,
    segments: List[Dict],
    duration_seconds: float,
    credits_used: int,
    source_name: str = "Live session",
    content_type: str = "generic",
    content_type_confidence: float = 0.0,
    coach_mode: str = "off",
    coach_qa: Optional[List[Dict]] = None,
) -> str:
    """Save a finalized live transcription to Supabase.

    Returns:
        The task_id (same as session_id for live transcripts).
    """
    from app.services.supabase_client import get_supabase_client
    from datetime import datetime, timezone

    client = get_supabase_client()
    task_id = session_id  # Use session_id as task_id

    data = {
        "task_id": task_id,
        "user_id": user_id,
        "title": source_name,
        "transcript": transcript,
        "source_type": "live",
        "source_name": source_name,
        "content_type": content_type,
        "content_type_confidence": content_type_confidence,
        "status": "completed",
        "duration_seconds": int(duration_seconds),
        "credits_cost": credits_used,
        "from_cache": False,
        "created_via": "webapp",
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "coach_mode": coach_mode,
        "coach_qa": coach_qa or [],
    }
    
    try:
        client.from_("transcriptions").insert(data).execute()
        logger.info(f"[LiveService] Saved live transcript {task_id} to Supabase")
    except Exception as e:
        logger.error(f"[LiveService] Failed to save live transcript: {e}")
        raise ProcessingError(f"Failed to save live transcript: {e}")
    
    # Also store in Redis for immediate access (task:xxx hash)
    redis_client = get_redis_client()
    redis_client.hset(f"task:{task_id}", mapping={
        "status": "completed",
        "user_id": user_id,
        "transcript": transcript,
        "source_type": "live",
        "source_name": source_name,
        "content_type": content_type,
        "content_type_confidence": str(content_type_confidence),
        "duration_seconds": str(int(duration_seconds)),
        "credits_cost": str(credits_used),
        "coach_mode": coach_mode,
        "coach_qa": json.dumps(coach_qa or []),
        "created_at": str(time.time()),
        "completed_at": str(time.time()),
    })
    redis_client.expire(f"task:{task_id}", 86400)  # 24h TTL
    
    return task_id


def _format_timestamp(seconds: float) -> str:
    """Format seconds to HH:MM:SS."""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


# ── Preflight Check ───────────────────────────────────────────────────

def preflight_check(user_id: str) -> Dict[str, Any]:
    """Check if user can start a live session.
    
    Returns status info without modifying anything.
    """
    credit_info = _get_user_credit_info(user_id)
    active_count = get_active_session_count()
    
    # Existing session for this user. This is usually a session that DROPPED
    # (network blip) and is waiting in its grace window — so we offer to RESUME
    # it rather than hard-blocking. The client shows a "Resume last session"
    # action; if the user instead wants a fresh start they can stop the old one.
    existing_session = get_user_active_session(user_id)
    if existing_session:
        # How long ago the dropped connection was last heard from — the UI
        # tiers its offer on this (fresh drop -> Resume; older -> save & new).
        session = get_session(existing_session) or {}
        try:
            last_seen = float(session.get("last_seen") or session.get("started_at") or 0)
        except (TypeError, ValueError):
            last_seen = 0
        seconds_ago = int(time.time() - last_seen) if last_seen else None
        return {
            "can_start": False,
            "resumable_session_id": existing_session,
            "resumable_seconds_ago": seconds_ago,
            "resumable_coach_mode": session.get("coach_mode") or "off",
            "reason": "Your previous live session was saved. Stop it to start a new one.",
            "credits_available": credit_info["total_credits"],
            "credit_type": credit_info["credit_type"],
            "minutes_available": 0,
            "minutes_per_credit": credit_info["minutes_per_credit"],
            "active_sessions": active_count,
            "max_sessions": settings.MAX_LIVE_SESSIONS,
            "tier": credit_info["tier"],
        }
    
    # Tier-aware admission — mirrors create_session().
    allowance = get_tier_live_allowance(credit_info["tier"])
    can_start = (
        credit_info["can_use_live"]
        and credit_info["total_credits"] >= 1
        and active_count < allowance
    )

    # Calculate total minutes available
    total_minutes = 0
    free = credit_info["free_credits"]
    basic = credit_info["basic_credits"]
    pro = credit_info["pro_credits"]
    total_minutes = (free * 10) + (basic * 30) + (pro * 30)

    reason = None
    if not credit_info["can_use_live"]:
        reason = "Live transcription requires a trial, Basic, or Pro plan."
    elif credit_info["total_credits"] < 1:
        reason = "No credits available. Please purchase credits."
    elif active_count >= allowance:
        reason = LIVE_AT_CAPACITY_MESSAGE

    return {
        "can_start": can_start,
        "reason": reason,
        "credits_available": credit_info["total_credits"],
        "credit_type": credit_info["credit_type"],
        "minutes_available": total_minutes,
        "minutes_per_credit": credit_info["minutes_per_credit"],
        "active_sessions": active_count,
        "max_sessions": settings.MAX_LIVE_SESSIONS,
        "tier": credit_info["tier"],
    }
