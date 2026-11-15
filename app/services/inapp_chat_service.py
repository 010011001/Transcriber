"""Text conversations with your own assistant, inside SoundInked.

The Chat tab on the Voice/Chat AI page. Same assistant as the Voice tab and the
same one your website visitors get — a different way to talk to it, not a
different thing.

Deliberately a REAL, BILLED conversation rather than a free preview: it is the
same work as a website chat, it produces the same transcript, and two prices for
one thing is impossible to explain on a pricing page. Charged on the FIRST
assistant reply, so opening the tab and typing nothing costs nothing — the same
empty-session guard every other path applies.

State lives in Redis, keyed to the SESSION, and the owner is read from that
session rather than from anything the caller sends.
"""
import asyncio
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.config import settings
# Module (not name) import so tests can monkeypatch get_redis_client.
from app.services import redis_service

logger = logging.getLogger(__name__)


def get_redis_client():
    return redis_service.get_redis_client()


SESSION_PREFIX = "inappchat:sess:"
HISTORY_PREFIX = "inappchat:hist:"

SESSION_TTL_SEC = 7200        # 2h ceiling, matching the other conversation paths
STALE_GRACE_SEC = 900         # 15 min idle -> the sweep finalises it
# NOTE: prompt history depth is NOT set here — build_prompt trims to
# voice_agent_service.CHAT_HISTORY_TURNS. A MAX_HISTORY constant used to sit
# here, unused, advertising a different limit than the one actually applied.
MAX_MESSAGE_CHARS = 4000


class ChatError(Exception):
    """Caller-facing error (mapped to a status code by the route)."""

    def __init__(self, message: str, status_code: int = 400, code: str = "chat_error"):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _skey(session_id: str) -> str:
    return f"{SESSION_PREFIX}{session_id}"


def _hkey(session_id: str) -> str:
    return f"{HISTORY_PREFIX}{session_id}"


def _decode(raw: Dict) -> Dict[str, str]:
    return {
        (k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
        for k, v in (raw or {}).items()
    }


def _load(session_id: str) -> Optional[Dict[str, str]]:
    raw = get_redis_client().hgetall(_skey(session_id))
    return _decode(raw) if raw else None


def _history(session_id: str) -> List[Dict[str, str]]:
    try:
        return [
            json.loads(r.decode() if isinstance(r, bytes) else r)
            for r in get_redis_client().lrange(_hkey(session_id), 0, -1)
        ]
    except Exception:
        return []


def _append(session_id: str, role: str, text: str) -> None:
    try:
        client = get_redis_client()
        client.rpush(_hkey(session_id), json.dumps({"role": role, "text": text}))
        client.expire(_hkey(session_id), SESSION_TTL_SEC)
    except Exception as e:
        logger.warning(f"[InAppChat] history append failed: {e}")


def _greeting_for(profile_id: Optional[str]) -> str:
    if not profile_id:
        return "Hi! How can I help?"
    try:
        from app.services.supabase_client import get_supabase_client
        res = (
            get_supabase_client().from_("assistant_knowledge")
            .select("content").eq("profile_id", profile_id)
            .eq("section", "voice_greeting").limit(1).execute()
        )
        rows = getattr(res, "data", None) or []
        if rows and (rows[0].get("content") or "").strip():
            return rows[0]["content"].strip()[:400]
    except Exception as e:
        logger.warning(f"[InAppChat] greeting fetch failed: {e}")
    return "Hi! How can I help?"


async def start_session(user_id: str, profile_id: Optional[str]) -> Dict[str, Any]:
    """Open a chat. Nothing is charged until the assistant actually replies."""
    from app.services.assistant_ownership import require_owned_assistant
    try:
        await asyncio.to_thread(require_owned_assistant, user_id, profile_id)
    except ValueError:
        raise ChatError('Assistant not found.', 404, 'profile_not_found') from None
    session_id = str(uuid.uuid4())
    now = time.time()
    greeting = _greeting_for(profile_id)

    client = get_redis_client()
    client.hset(_skey(session_id), mapping={
        "user_id": user_id,
        "profile_id": profile_id or "",
        "started_at": str(now),
        "last_seen": str(now),
        "billed": "0",
    })
    client.expire(_skey(session_id), SESSION_TTL_SEC)

    # Seed the greeting as the assistant's first turn. The UI shows it
    # immediately, so without this the model believes it has not spoken yet and
    # opens its first real reply by greeting all over again.
    if greeting:
        _append(session_id, "assistant", greeting)

    return {
        "session_id": session_id,
        "greeting": greeting,
        "credits_per_conversation": settings.CHAT_CREDITS_PER_SESSION,
    }


async def run_turn(user_id: str, session_id: str, message: str, owner_profile: Optional[dict] = None) -> Dict[str, Any]:
    """One message in, one reply out. Bills once, on the first reply."""
    from app.services import voice_agent_service as va

    text = (message or "").strip()
    if not text:
        raise ChatError("Type a message first.", 422, "empty_message")
    if len(text) > MAX_MESSAGE_CHARS:
        raise ChatError("That message is too long.", 413, "message_too_long")

    session = _load(session_id)
    # Ownership comes from the stored session, never from the request — a
    # session id alone must not let one account talk on another's credits.
    if not session or session.get("user_id") != user_id:
        raise ChatError("That conversation has ended. Start a new one.", 404, "session_not_found")

    first_reply = session.get("billed") != "1"
    if first_reply:
        from app.services.user_service import get_paid_credits
        if get_paid_credits(user_id) < settings.CHAT_CREDITS_PER_SESSION:
            raise ChatError("You're out of credits.", 402, "no_credits")

    profile_id = session.get("profile_id") or None
    from app.services.assistant_ownership import require_owned_assistant
    try:
        await asyncio.to_thread(require_owned_assistant, user_id, profile_id)
    except ValueError:
        raise ChatError('Assistant not found.', 404, 'profile_not_found') from None
    persona = await va.get_persona(profile_id, max_chars=settings.WIDGET_PERSONA_MAX_CHARS)

    from app.services.user_service import get_user_profile
    from app.services.timezone_service import business_timezone
    try:
        owner_profile = owner_profile or await asyncio.to_thread(get_user_profile,user_id)
        user_name = va.get_user_display_name(owner_profile)
    except Exception:
        user_name = ""

    from app.services.voice_tools import ToolContext
    context = ToolContext(user_id=user_id,profile_id=profile_id,
                          timezone=business_timezone(owner_profile or {}),channel=va.CHAT_CHANNEL,surface='app')
    reply = await va.generate_reply(
        text, _history(session_id), persona, user_name,
        channel=va.CHAT_CHANNEL,
        tool_context=context,
    )
    if not reply:
        raise ChatError("The assistant couldn't reply just then. Try again.", 502, "generation_failed")

    # The assistant can close a finished conversation itself; markers never
    # reach the screen. Two steps — ask whether there is anything else, and only
    # close once the answer is no. Same rule as the widget.
    sess = _load(session_id) or {}
    reply, wrap_asked, ended = va.split_end_signal(
        reply, already_asked=sess.get("wrap_asked") == "1", user_text=text,
    )
    if not reply:
        reply = "Thanks for chatting. Have a great day!"

    _append(session_id, "user", text)
    _append(session_id, "assistant", reply)

    client = get_redis_client()
    client.hset(_skey(session_id), mapping={
        "last_seen": str(time.time()),
        # Step 1 of the close; resets on any turn without a marker.
        "wrap_asked": "1" if wrap_asked else "0",
    })
    client.expire(_skey(session_id), SESSION_TTL_SEC)

    charged = 0.0
    if first_reply:
        charged = _bill(user_id, session_id)

    if ended:
        # Finalise AFTER billing so a hang-up still counts as the conversation
        # it was, and the transcript lands in Transcripts as usual.
        try:
            end_session(session_id, user_id=user_id)
        except Exception as e:  # noqa: BLE001 — never fail a delivered reply
            logger.warning(f"[InAppChat] assistant-initiated close failed (swallowed): {e}")

    return {"reply": reply, "credits_charged": charged, "ended": ended,
            'sources':context.extra.get('knowledge_sources',[])}


def _bill(user_id: str, session_id: str) -> float:
    """Charge once per conversation.

    The flag is claimed with HSETNX before the charge, so two turns racing (a
    double-click, a retry) cannot both bill.
    """
    amount = float(settings.CHAT_CREDITS_PER_SESSION)
    if amount <= 0:
        return 0.0
    try:
        client = get_redis_client()
        if not client.hsetnx(_skey(session_id), "billed_lock", "1"):
            return 0.0
        client.hset(_skey(session_id), "billed", "1")
    except Exception as e:
        logger.warning(f"[InAppChat] bill claim failed: {e}")
        return 0.0

    try:
        from app.services.user_service import consume_transcription_credit
        consume_transcription_credit(user_id, amount=amount)
        return amount
    except Exception as e:
        logger.error(f"[InAppChat] credit charge FAILED for {user_id}: {e}")
        return 0.0


def end_session(session_id: str, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Finish a chat: save it to Transcripts, then clear Redis.

    user_id=None is the sweep path (it trusts the stored owner).
    """
    session = _load(session_id)
    if not session:
        return {"ended": False}
    owner = session.get("user_id")
    if user_id is not None and owner != user_id:
        return {"ended": False}

    history = _history(session_id)
    saved = False
    # Same empty-session rule as everywhere else: if the person never spoke,
    # there is nothing worth keeping and nothing was charged.
    if any(t.get("role") == "user" for t in history):
        try:
            from app.services import voice_agent_service as va
            started = float(session.get("started_at") or time.time())
            va.save_voice_ai_transcript(
                user_id=owner,
                session_id=f"chat-{session_id[:12]}",
                turns=[
                    {"role": t.get("role", "user"), "start": 0.0, "end": 0.0,
                     "text": t.get("text", "")}
                    for t in history
                ],
                duration_seconds=max(0.0, time.time() - started),
                credits_used=float(settings.CHAT_CREDITS_PER_SESSION)
                if session.get("billed") == "1" else 0.0,
                # Its own title so a typed conversation is distinguishable from a
                # spoken one at a glance; same source_type because both are the
                # owner talking to their own assistant.
                title_prefix="Chat AI",
                source_type='assistant_chat',
            )
            saved = True
        except Exception as e:
            logger.error(f"[InAppChat] transcript save failed: {e}")

    client = get_redis_client()
    client.delete(_skey(session_id))
    client.delete(_hkey(session_id))
    return {"ended": True, "saved": saved}


def sweep_stale_chat_sessions() -> int:
    """Finalise chats abandoned past the idle window.

    People close a tab rather than clicking End, so this — not the client — is
    the reliable end-of-conversation signal, exactly as for the widget.
    """
    ended = 0
    try:
        client = get_redis_client()
        now = time.time()
        for key in client.scan_iter(match=f"{SESSION_PREFIX}*", count=100):
            key_s = key.decode() if isinstance(key, bytes) else key
            session_id = key_s.split(SESSION_PREFIX, 1)[-1]
            session = _load(session_id)
            if not session:
                continue
            try:
                last_seen = float(session.get("last_seen") or session.get("started_at") or 0)
            except (TypeError, ValueError):
                last_seen = 0
            if last_seen and (now - last_seen) < STALE_GRACE_SEC:
                continue
            try:
                if end_session(session_id).get("ended"):
                    ended += 1
            except Exception as e:
                logger.warning(f"[InAppChatSweep] failed for {session_id}: {e}")
    except Exception as e:
        logger.warning(f"[InAppChatSweep] sweep error: {e}")
    return ended
