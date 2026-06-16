"""Real-time AI coach for live transcription.

Responsibilities:
  1. Trigger detection  — lightweight keyword/regex per mode (no LLM)
  2. 15-second per-session cooldown stored in Redis
  3. Suggestion generation — short Ollama call with 3-segment context
  4. WebSocket push of a `suggestion` envelope

Design constraints:
  - Always runs as an asyncio.create_task (fire-and-forget)
  - NEVER raises — all errors are logged and silently swallowed
  - On failure, still records cooldown to avoid rapid retry storms
  - Works with or without a knowledge-base profile_id
"""
import asyncio
import logging
import re
import time
from typing import Literal, Optional

from app.config import settings
from app.services.redis_service import get_redis_client

logger = logging.getLogger(__name__)


# ── Cooldown ────────────────────────────────────────────────────────

COOLDOWN_SECONDS = 15
_COOLDOWN_KEY = "coach:cooldown:{session_id}"


async def _check_and_set_cooldown(session_id: str) -> bool:
    """Return True (suggestion allowed) and atomically set the cooldown key.

    Fail OPEN — if Redis is unavailable, allow the suggestion through so
    coach features degrade gracefully rather than going completely dark.
    """
    if not session_id:
        return True
    try:
        r = get_redis_client()
        key = _COOLDOWN_KEY.format(session_id=session_id)
        # SET key 1 NX EX=15 — only succeeds if the key is absent.
        result = r.set(key, "1", nx=True, ex=COOLDOWN_SECONDS)
        # result is True if key was newly set (cooldown was clear).
        return bool(result)
    except Exception as e:
        logger.warning(f"[CoachService] Cooldown check failed (allowing): {e}")
        return True


async def _force_cooldown(session_id: str) -> None:
    """Set the cooldown key regardless of its current state.

    Called after a failed Ollama attempt so we don't retry in a tight loop.
    """
    if not session_id:
        return
    try:
        r = get_redis_client()
        key = _COOLDOWN_KEY.format(session_id=session_id)
        r.set(key, "1", ex=COOLDOWN_SECONDS)
    except Exception:
        pass


# ── Q&A persistence (interview mode only) ───────────────────────────

# Redis list holding the generated question→answer pairs for a session.
# Read at finalize and saved to transcriptions.coach_qa. Best-effort:
# failure here must never affect the live suggestion the user is reading.
_QA_KEY = "coach:qa:{session_id}"
_QA_TTL = 14400  # 4h — well beyond any session; deleted explicitly at finalize


async def _record_qa(session_id: str, question: str, answer: str, ts: float) -> None:
    """Append one {question, answer, timestamp} pair to the session's Q&A list."""
    if not session_id:
        return
    try:
        import json
        r = get_redis_client()
        key = _QA_KEY.format(session_id=session_id)
        r.rpush(key, json.dumps({"question": question, "answer": answer, "timestamp": ts}))
        r.expire(key, _QA_TTL)
    except Exception as e:
        logger.warning(f"[CoachService] Q&A record failed (non-fatal): {e}")


def get_session_qa(session_id: str) -> list[dict]:
    """Return all recorded Q&A pairs for a session (oldest first). Sync —
    called from finalize_session in live_transcription_service."""
    if not session_id:
        return []
    try:
        import json
        r = get_redis_client()
        raw = r.lrange(_QA_KEY.format(session_id=session_id), 0, -1)
        out = []
        for item in raw:
            s = item.decode() if isinstance(item, bytes) else item
            out.append(json.loads(s))
        return out
    except Exception as e:
        logger.warning(f"[CoachService] Q&A read failed (non-fatal): {e}")
        return []


def clear_session_qa(session_id: str) -> None:
    """Delete the session's Q&A list. Called at finalize/abort cleanup."""
    if not session_id:
        return
    try:
        get_redis_client().delete(_QA_KEY.format(session_id=session_id))
    except Exception:
        pass


# ── Trigger detection ────────────────────────────────────────────────

# Interview: segment ends with "?", or starts with / contains interrogative
_INTERVIEW_QUESTION_RE = re.compile(
    r"\?$"
    r"|\b(what|why|how|when|where|who|which|can you|could you|"
    r"tell me about|tell me more|describe|walk me through|"
    r"explain|give me an example|have you ever|what's your)",
    re.IGNORECASE,
)

# Sales: hesitation / objection language
_SALES_OBJECTION_RE = re.compile(
    r"\b(but|however|although|i'm not sure|not sure|"
    r"too expensive|costs? too much|out of budget|can't afford|"
    r"need to think|think about it|get back to you|maybe later|"
    r"not convinced|not a priority|what if|concerned|concern|"
    r"already have|already use|we use)",
    re.IGNORECASE,
)


def _triggers(text: str, mode: str) -> bool:
    """Return True if text contains a trigger for the given mode."""
    if not text or not text.strip():
        return False
    stripped = text.strip()
    if mode == "interview":
        return bool(_INTERVIEW_QUESTION_RE.search(stripped))
    if mode == "sales":
        return bool(_SALES_OBJECTION_RE.search(stripped))
    return False


# ── Prompt builders ─────────────────────────────────────────────────

def _build_prompt(triggering_segment: str, context_segments: list[str], mode: str, knowledge: str = "") -> tuple[str, str]:
    """Return (system_prompt, user_prompt) for Ollama."""
    # Context = up to 3 recent segments joined, with triggering segment last.
    context_text = " ".join(context_segments) if context_segments else triggering_segment

    if mode == "interview":
        system = (
            "You are helping a job candidate respond to interview questions in real "
            "time. Given the interviewer's question and the candidate's background, "
            "write a SHORT first-person answer (2-3 sentences max, ~40-50 words) the "
            "candidate can read aloud naturally. Use SPECIFIC details from their "
            "background (companies, technologies, metrics, achievements) when relevant "
            "to the question — don't be generic. Sound natural and conversational, not "
            "like a resume. Respond with ONLY the answer text, no preamble, no quotation marks."
        )
        user = (
            f"Recent conversation:\n{context_text}\n\n"
            f"The interviewer just asked: \"{triggering_segment}\"\n"
        )
        if knowledge:
            user += f"\nCandidate's background:\n{knowledge}\n"
        
        user += "\nWrite the candidate's answer to this question."
    else:  # sales
        system = (
            "You are a real-time sales coach. Give ONE brief talking point or response "
            "the salesperson can use immediately. Maximum 25 words. "
            "Respond with ONLY the suggestion — no preamble, no label, no bullet."
        )
        user = (
            f"Recent conversation:\n{context_text}\n\n"
            f"The prospect just said: \"{triggering_segment}\"\n"
        )
        if knowledge:
            user += f"\nBackground knowledge:\n{knowledge}\n"
        
        user += (
            "\nThis sounds like a hesitation or objection. "
            "Suggest ONE brief talking point or response the salesperson could use."
        )
    return system, user


def _category_for(mode: str, text: str) -> str:
    """Pick the most descriptive category label for the WS envelope."""
    if mode == "interview":
        return "suggested_answer"
    # Sales: distinguish objection vs. general hesitation
    if _SALES_OBJECTION_RE.search(text or ""):
        return "objection"
    return "talking_point"


# ── Ollama call (runs in executor — blocking) ───────────────────────

def _call_ollama_sync(system: str, user: str, timeout_sec: int = 10) -> Optional[str]:
    """Synchronous Ollama call, run via run_in_executor to stay non-blocking.

    Uses the light interview model (OLLAMA_INTERVIEW_MODEL) with a tight
    token budget for fast, low-latency answers the user reads aloud. The
    heavy OLLAMA_MODEL stays reserved for AI Studio summaries/synthesis.
    Returns None on any error.
    """
    import threading

    result_holder: list = [None]

    def _generate():
        try:
            from app.services.ollama_key_pool import get_ollama_key_pool
            pool = get_ollama_key_pool()

            # Round-robin the key pool (skips rate-limited/cooling keys).
            # Short max_wait: a real-time answer is useless if it arrives
            # 30s late, so fail fast and let the next trigger try again.
            client = pool.get_client(max_wait=5.0)

            response = client.generate(
                model=settings.OLLAMA_INTERVIEW_MODEL,
                prompt=user,
                system=system,
                options={"temperature": 0.3, "num_predict": 120},
            )
            raw = (response.get("response") or "").strip()
            logger.info(f"[CoachService DEBUG] Raw Ollama response: {repr(raw)}")
            
            # Strip <think>...</think> blocks (Qwen3.5 thinking mode)
            raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
            # Strip any accidental markdown / JSON fencing
            raw = re.sub(r"^```[a-z]*\s*", "", raw)
            raw = re.sub(r"\s*```\s*$", "", raw)
            result_holder[0] = raw.strip() or None
        except Exception as e:
            logger.warning(f"[CoachService] Ollama call failed: {e}")
            result_holder[0] = None

    t = threading.Thread(target=_generate, daemon=True)
    t.start()
    t.join(timeout=timeout_sec)

    if t.is_alive():
        logger.warning(f"[CoachService] Ollama timed out after {timeout_sec}s — skipping")
        return None

    return result_holder[0]


# ── KB retrieval (optional — non-blocking, non-fatal) ───────────────

async def _get_knowledge(profile_id: Optional[str], mode: str) -> str:
    """Fetch a compact KB snippet for the profile if one is provided.

    Returns "" on any failure or when no profile is set — the coach
    works without KB, just with fewer personalised details.
    """
    if not profile_id:
        return ""

    sections_map = {
        "interview": ["experience", "skills", "about_me", "achievements", "free_text"],
        "sales":     ["objections", "pricing", "product", "case_studies", "free_text"],
    }
    sections = sections_map.get(mode, [])
    if not sections:
        return ""

    def _fetch() -> str:
        try:
            from app.services.supabase_client import get_supabase_client
            client = get_supabase_client()
            res = (
                client.from_("assistant_knowledge")
                .select("section, content, sort_order")
                .eq("profile_id", profile_id)
                .in_("section", sections)
                .order("sort_order", desc=False)
                .execute()
            )
            rows = getattr(res, "data", None) or []
            chunks = [f"[{row['section']}]\n{row['content']}" for row in rows]
            blob = "\n\n".join(chunks)
            return blob[:1500]  # keep prompt fast
        except Exception as e:
            logger.warning(f"[CoachService] KB fetch failed silently: {e}")
            return ""

    return await asyncio.get_event_loop().run_in_executor(None, _fetch)


# ── Top-level entry point (called from live.py) ─────────────────────


async def maybe_send_coach_suggestion(
    websocket,
    session_id: str,
    recent_segments: list[str],
    mode: str,
    profile_id: Optional[str] = None,
) -> None:
    """Fire-and-forget entry point used by the WebSocket handler."""
    logger.info(f"[CoachService DEBUG] invoked for session={session_id}, mode={mode}, segments={len(recent_segments)}")
    
    if mode in (None, "", "off"):
        logger.info(f"[CoachService DEBUG] dropped: mode is {mode}")
        return
    if not recent_segments:
        logger.info("[CoachService DEBUG] dropped: no segments")
        return

    try:
        triggering = recent_segments[-1] if recent_segments else ""
        context = recent_segments[:-1]

        logger.info(f"[CoachService DEBUG] checking triggers for: '{triggering}'")
        if not _triggers(triggering, mode):
            logger.info("[CoachService DEBUG] dropped: no trigger matched")
            return


        # ── 2. Cooldown check ────────────────────────────────────────
        allowed = await _check_and_set_cooldown(session_id)
        if not allowed:
            logger.debug(f"[CoachService] Cooldown active for session {session_id} — skipping")
            return

        logger.info(
            f"[CoachService] Trigger detected (mode={mode}, session={session_id}): "
            f"\"{triggering[:80]}...\""
        )

        # ── 3. Optional KB retrieval ─────────────────────────────────
        knowledge = await _get_knowledge(profile_id, mode)

        # ── 4. Build prompt ──────────────────────────────────────────
        system_prompt, user_prompt = _build_prompt(triggering, context, mode, knowledge)

        # ── 5. Ollama call (blocking — run in executor) ─────────────
        suggestion_text = await asyncio.get_event_loop().run_in_executor(
            None,
            _call_ollama_sync,
            system_prompt,
            user_prompt,
            10,  # timeout seconds
        )

        # Always record cooldown even on failure to prevent tight retries
        if suggestion_text is None:
            logger.info(f"[CoachService] No suggestion generated for session {session_id}")
            # Cooldown already set by _check_and_set_cooldown above
            return

        # ── 6. Push to frontend ──────────────────────────────────────
        category = _category_for(mode, triggering)
        ts = round(time.time(), 2)
        await websocket.send_json({
            "type": "suggestion",
            "category": category,
            "text": suggestion_text,
            "timestamp": ts,
        })

        # ── 7. Persist Q&A (interview only) so the saved transcript can
        # show a pre-populated card. Best-effort — never blocks the push.
        if mode == "interview":
            await _record_qa(session_id, triggering, suggestion_text, ts)

        logger.info(
            f"[CoachService] Suggestion pushed (mode={mode}, category={category}, "
            f"session={session_id}): \"{suggestion_text[:60]}\""
        )

    except Exception as e:
        # Last-resort guard — must NEVER propagate to the WS handler.
        logger.warning(f"[CoachService] fire-and-forget error (swallowed): {e}")
        # Ensure we still set cooldown so a broken state doesn't loop
        try:
            await _force_cooldown(session_id)
        except Exception:
            pass
