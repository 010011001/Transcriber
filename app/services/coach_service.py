"""Real-time AI coach for live transcription.

Three responsibilities, all in service of pushing a `coach_suggestion`
envelope to the WebSocket client after each committed final segment:

  3a. Intent detection       — keyword + `?` regex on recent transcript
  3b. Knowledge retrieval    — pull relevant KB sections for the intent
  3c. Suggestion generation  — call Ollama with the assembled context

Plus a 15s per-session Redis cooldown so we don't fire on every segment
when the trigger keyword recurs.

All Ollama failures are silent — the coach must NEVER surface errors to
the user or block transcript delivery.
"""
import asyncio
import json
import logging
import re
import time
from typing import Literal, Optional

from app.config import settings
from app.services.redis_service import get_redis_client
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)


# ── Intent triggers (from spec) ─────────────────────────────────────

INTENT_TRIGGERS = {
    "objection": [
        "too expensive", "costs too much", "out of budget", "can't afford",
        "already have", "already use", "currently use", "we use",
        "not sure", "need to think", "think about it", "get back to you",
        "not the right time", "maybe later", "not a priority",
        "competitor_placeholder",  # replace with actual competitor names later
    ],
    "buying_signal": [
        "how much", "what's the price", "pricing", "cost",
        "next steps", "how do we start", "get started", "sign up",
        "timeline", "when can", "how long", "how soon",
        "can you send", "send me", "proposal", "contract",
    ],
    "question_to_user": [
        "tell me about yourself", "tell me about your", "walk me through",
        "describe a time", "give me an example", "how would you",
        "what would you do", "why did you", "what are your",
        "where do you see", "what's your experience", "have you ever",
    ],
    # "direct_question" is detected via regex (last segment ends with ?)
    # rather than keyword — see detect_intent().
}


INTENT_TO_SECTIONS = {
    "objection":        ["objections", "pricing", "product", "case_studies"],
    "buying_signal":    ["pricing", "product", "case_studies"],
    "question_to_user": ["experience", "skills", "about_me", "achievements"],
    "direct_question":  ["experience", "skills", "about_me", "product", "free_text"],
}


# ── System prompts (from spec) ──────────────────────────────────────

SALES_PROMPT = (
    "You are a real-time sales coach. The user is on a live sales call. "
    "Based on the conversation excerpt and the product knowledge provided, "
    "give 2-3 short, actionable bullet points the salesperson can use RIGHT NOW. "
    "Be specific. Be concise. Each bullet max 15 words. "
    "Do not use filler phrases. Do not explain yourself. "
    "Respond ONLY with a JSON array of strings: [\"bullet 1\", \"bullet 2\", \"bullet 3\"]"
)

INTERVIEW_PROMPT = (
    "You are a real-time interview coach. The candidate is in a live interview. "
    "Based on the question asked and the candidate's background provided, "
    "give 2-3 short bullet points to guide their answer RIGHT NOW. "
    "Be specific to their actual experience. Each bullet max 15 words. "
    "Do not use filler phrases. Do not explain yourself. "
    "Respond ONLY with a JSON array of strings: [\"bullet 1\", \"bullet 2\", \"bullet 3\"]"
)


# ── 3a. Intent detection ────────────────────────────────────────────


def detect_intent(recent_text: str) -> Optional[str]:
    """Return a detected intent string, or None if no trigger fires.

    Detection priority:
      1. direct_question — last sentence of the text ends with '?'
      2. objection / buying_signal / question_to_user — first keyword match
    """
    if not recent_text or not recent_text.strip():
        return None

    # direct_question: take the last sentence from the text and check
    # if it ends with '?'. A "sentence" is anything after the last
    # terminator (. ! ? ; :). If the text has no terminator, treat the
    # whole text as the last segment.
    text = recent_text.strip()
    # Find the last sentence terminator in forward order.
    last_terminator = -1
    for m in re.finditer(r"[.!?;:]", text):
        last_terminator = m.end()
    last_seg = text[last_terminator:].strip() if last_terminator >= 0 else text
    if last_seg.rstrip().endswith("?"):
        return "direct_question"

    # Keyword scan on the lowercased full text.
    lower = text.lower()
    for intent, phrases in INTENT_TRIGGERS.items():
        for phrase in phrases:
            if phrase.lower() in lower:
                return intent

    return None


# ── 3b. Knowledge retrieval ─────────────────────────────────────────


async def get_knowledge_for_intent(profile_id: str, intent: str) -> str:
    """Fetch the knowledge sections that match the given intent.

    Returns a single string with section headers, truncated to ~2000
    characters to keep Ollama prompts fast.

    Never raises — returns "" on any DB error.
    """
    sections = INTENT_TO_SECTIONS.get(intent, [])
    if not sections or not profile_id:
        return ""

    def _fetch() -> str:
        try:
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
            # Truncate to 2000 chars to keep Ollama fast.
            return blob[:2000]
        except Exception as e:
            logger.warning(f"[CoachService] KB fetch failed silently: {e}")
            return ""

    return await asyncio.get_event_loop().run_in_executor(None, _fetch)


# ── Cooldown ────────────────────────────────────────────────────────

COOLDOWN_TTL_SECONDS = 15
COOLDOWN_KEY_PREFIX = "coach:cooldown:"


async def check_cooldown(session_id: str) -> bool:
    """Return True if a suggestion is allowed (no recent one in the
    last 15 seconds for this session).

    Fail OPEN — if Redis is down, allow the suggestion through. Better
    to over-fire than to silently kill the coach.
    """
    if not session_id:
        return True
    try:
        r = get_redis_client()
        key = f"{COOLDOWN_KEY_PREFIX}{session_id}"
        if r.exists(key):
            return False
        r.set(key, "1", ex=COOLDOWN_TTL_SECONDS)
        return True
    except Exception as e:
        logger.warning(f"[CoachService] cooldown check failed (allowing): {e}")
        return True


# ── 3c. Suggestion generation ───────────────────────────────────────


def _strip_think_tags(text: str) -> str:
    """Remove <think>...</think> blocks — mirrors OllamaProcessor's
    helper. Qwen3.5 and similar models emit thinking blocks that
    must be stripped before parsing the actual answer.
    """
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


async def get_coach_suggestion(
    recent_transcript: str,
    intent: str,
    knowledge_context: str,
    mode: Literal["interview", "sales"],
) -> Optional[list[str]]:
    """Call Ollama and return a list of 2-3 bullet strings, or None on
    any failure (network, parse, model error, etc.).

    Never raises. Logs warnings only.
    """
    system = SALES_PROMPT if mode == "sales" else INTERVIEW_PROMPT
    user_msg = (
        f"Recent transcript:\n{recent_transcript}\n\n"
        f"Detected intent: {intent}\n\n"
        f"Relevant knowledge:\n{knowledge_context or '(none)'}\n\n"
        "Respond with ONLY a JSON array of 2-3 short bullets."
    )

    def _call_ollama() -> Optional[list[str]]:
        try:
            from app.services.ollama_key_pool import get_ollama_key_pool
            pool = get_ollama_key_pool()
            client = pool.get_client(max_wait=5.0)
            response = client.generate(
                model=settings.OLLAMA_MODEL,
                prompt=user_msg,
                system=system,
                options={"temperature": 0.4, "num_predict": 200},
            )
            text = (response.get("response") or "").strip()
            text = _strip_think_tags(text)
            if not text:
                return None
            # The model is asked to return a JSON array. Sometimes it
            # wraps it in ```json ... ``` fences — strip those.
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```\s*$", "", text)
            bullets = json.loads(text)
            if not isinstance(bullets, list):
                return None
            # Coerce to strings, strip, cap to 3, truncate each to ~120 chars.
            cleaned = [str(b).strip()[:120] for b in bullets if str(b).strip()]
            return cleaned[:3] if cleaned else None
        except Exception as e:
            logger.warning(f"[CoachService] Ollama call/parse failed silently: {e}")
            return None

    return await asyncio.get_event_loop().run_in_executor(None, _call_ollama)


# ── Top-level wrapper (called from live.py) ─────────────────────────


async def maybe_send_coach_suggestion(
    websocket,
    session_id: str,
    recent_segments: list[str],
    mode: str,
    profile_id: Optional[str],
):
    """Fire-and-forget entry point used by the WebSocket handler.

    No-op if mode is 'off', profile_id is falsy, or the cooldown is
    active. Runs intent detection, KB retrieval, and Ollama in the
    background; on success, pushes a `coach_suggestion` envelope to
    the client.

    MUST NEVER raise — wraps everything in a broad try/except.
    """
    if mode in (None, "", "off"):
        return
    if not profile_id:
        return
    if not recent_segments:
        return

    try:
        # Build the rolling window of the last 3 segments joined by space.
        # Per the user's decision in plan review, this gives better
        # keyword context across sentence boundaries than single-segment.
        recent_text = " ".join(recent_segments[-3:])

        if not await check_cooldown(session_id):
            return

        intent = detect_intent(recent_text)
        if intent is None:
            return

        if mode not in ("interview", "sales"):
            return

        knowledge = await get_knowledge_for_intent(profile_id, intent)
        bullets = await get_coach_suggestion(
            recent_text, intent, knowledge, mode  # type: ignore[arg-type]
        )

        if bullets:
            await websocket.send_json({
                "type": "coach_suggestion",
                "bullets": bullets,
                "intent": intent,
            })
    except Exception as e:
        # Last-resort guard — must NEVER propagate.
        logger.warning(f"[CoachService] fire-and-forget error: {e}")
