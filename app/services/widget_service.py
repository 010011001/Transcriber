"""Embeddable support widget (Web Assistant) — anonymous visitor sessions.

The in-app Voice AI is a logged-in Pro user talking to their own assistant. This
module is the opposite end: a STRANGER on the customer's website talking to that
same assistant, with no account and no login.

Removing the login removes the natural protection that every conversation cost a
paying user their own credits. Everything defensive here exists because of that:

    origin allowlist  ->  signed short-lived visitor token  ->  per-visitor rate
    limit  ->  per-session message cap  ->  per-widget daily cap  ->  owner
    credit floor  ->  kill switch

`public_key` identifies, it does not authorize: it ships in the HTML source of
the customer's site. The visitor token is what actually gates requests, and the
widget_id/user_id are read from the SIGNED token, never from caller input — a
visitor can therefore never point a conversation at another account's assistant
or spend another account's credits.

Storage: conversation history lives ONLY in Redis under the session TTL. Nothing
reaches Postgres unless the owner explicitly set store_conversations=true on
their widget; they are the data controller for their visitors' messages, so that
call (and the duty to disclose it) is theirs. Aggregate day counters are always
kept — they contain no content and no visitor identity, and without them an
owner cannot tell whether the widget is helping or embarrassing them.

Billing: WIDGET_CHAT_CREDITS_PER_SESSION, charged on the FIRST assistant reply
rather than on widget open, so an opened-and-abandoned widget costs nothing.
This mirrors the empty-session guard the voice paths already apply.
"""
import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.config import settings
# Module (not name) import: tests monkeypatch redis_service.get_redis_client,
# so the lookup must happen at call time — same reason ws_ticket_service does it.
from app.services import redis_service


def get_redis_client():
    return redis_service.get_redis_client()

logger = logging.getLogger(__name__)

WIDGET_MODES = ("chat", "voice", "both")


def widget_mode(config: Dict[str, Any]) -> str:
    """How this widget lets visitors talk to it: chat, voice, or both.

    Falls back to the legacy voice_enabled boolean for any row written before
    the mode column existed, so an un-migrated database still behaves exactly
    as its owner configured rather than silently switching everyone to voice.
    """
    if not settings.ASSISTANT_VOICE_ENABLED:
        return 'chat'
    mode = (config.get("mode") or "").strip().lower()
    if mode in WIDGET_MODES:
        return mode
    return "both" if config.get("voice_enabled") else "chat"


SESSION_PREFIX = "widget:sess:"
HISTORY_PREFIX = "widget:hist:"
DAILY_PREFIX = "widget:daily:"

# Idle window before the sweep finalizes an abandoned conversation. Chat
# visitors close the tab rather than clicking anything, so the sweep — not the
# client — is the reliable end-of-session signal.
STALE_GRACE_SEC = 900  # 15 min

# Phrases that mean "I could not help with this". Counted (not stored) so the
# owner learns what to add to their knowledge base — by far the most actionable
# number a privacy-preserving widget can give them.
_UNANSWERED_MARKERS = (
    "i don't know", "i do not know", "i'm not sure", "i am not sure",
    "i don't have", "i do not have", "can't help with that",
    "cannot help with that", "pass that on", "pass this on",
    "someone will get back", "get back to you",
)


class WidgetError(Exception):
    """Visitor-facing error (mapped to a status code by the route)."""

    def __init__(self, message: str, status_code: int = 400, code: str = "widget_error"):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


# ── small helpers ─────────────────────────────────────────────────────────

def _now() -> float:
    return time.time()


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _decode(raw: Dict) -> Dict[str, str]:
    return {
        (k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
        for k, v in (raw or {}).items()
    }


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ── Visitor session token ─────────────────────────────────────────────────
# HMAC-signed, short-lived, and carrying the widget it was issued for. Built
# from hmac/hashlib rather than a JWT library because the payload is three
# fields and the verification rules are ours — fewer moving parts to get wrong
# on an endpoint reachable by anyone on the internet.

def mint_visitor_token(widget_id: str, origin: str) -> tuple[str, str]:
    """Return (token, visitor_id). visitor_id is a random server-issued opaque
    id — never an IP, never a fingerprint. It exists to rate-limit one session
    and dies with the Redis TTL."""
    visitor_id = secrets.token_urlsafe(18)
    payload = {
        "w": widget_id,
        "v": visitor_id,
        "o": origin or "",
        "exp": int(_now()) + settings.WIDGET_SESSION_TTL_SEC,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    sig = hmac.new(_token_secret(), raw, hashlib.sha256).digest()
    return f"{_b64e(raw)}.{_b64e(sig)}", visitor_id


def verify_visitor_token(token: str) -> Optional[Dict[str, Any]]:
    """Decode + verify a visitor token. Returns the payload, or None if the
    token is malformed, tampered with, or expired."""
    if not token or "." not in token:
        return None
    try:
        raw_b64, sig_b64 = token.split(".", 1)
        raw = _b64d(raw_b64)
        expected = hmac.new(_token_secret(), raw, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64d(sig_b64)):
            return None
        payload = json.loads(raw)
    except Exception:
        return None
    if int(payload.get("exp", 0)) < int(_now()):
        return None
    return payload


def _token_secret() -> bytes:
    secret = (settings.WIDGET_TOKEN_SECRET or "").strip()
    if not secret:
        # Fail CLOSED. An unsigned-equivalent token would let anyone mint a
        # session for any widget and spend that owner's credits.
        raise WidgetError(
            "Widget is not configured on this server.", 503, "widget_not_configured"
        )
    return secret.encode()


# ── Widget config ─────────────────────────────────────────────────────────

def get_widget_by_public_key(public_key: str) -> Optional[Dict[str, Any]]:
    if not public_key:
        return None
    try:
        from app.services.supabase_client import get_supabase_client
        res = (
            get_supabase_client()
            .from_("widget_configs")
            .select("*")
            .eq("public_key", public_key)
            .limit(1)
            .execute()
        )
        rows = getattr(res, "data", None) or []
        return rows[0] if rows else None
    except Exception as e:
        logger.warning(f"[Widget] config lookup failed: {e}")
        return None


def get_widget_by_id(widget_id: str) -> Optional[Dict[str, Any]]:
    try:
        from app.services.supabase_client import get_supabase_client
        res = (
            get_supabase_client()
            .from_("widget_configs")
            .select("*")
            .eq("id", widget_id)
            .limit(1)
            .execute()
        )
        rows = getattr(res, "data", None) or []
        return rows[0] if rows else None
    except Exception as e:
        logger.warning(f"[Widget] config lookup by id failed: {e}")
        return None


def origin_allowed(config: Dict[str, Any], origin: str) -> bool:
    """Exact-match the browser's Origin against the owner's allowlist.

    An empty allowlist allows NOTHING. A widget that worked on any site the
    moment it was created is a widget a stranger can paste onto their own page
    and bill to this owner. Trivially spoofable by a script, so this is the
    cheap first layer and never the only one.
    """
    allowed = config.get("allowed_origins") or []
    if not allowed or not origin:
        return False
    normalized = origin.rstrip("/").lower()
    return any(normalized == (a or "").rstrip("/").lower() for a in allowed)


# ── Daily cap ─────────────────────────────────────────────────────────────

def _daily_key(widget_id: str) -> str:
    return f"{DAILY_PREFIX}{widget_id}:{_today()}"


def get_daily_count(widget_id: str) -> int:
    try:
        raw = get_redis_client().get(_daily_key(widget_id))
        return int(raw) if raw else 0
    except Exception:
        return 0  # fail open on the READ; the increment is what's authoritative


def _increment_daily(widget_id: str) -> int:
    try:
        client = get_redis_client()
        key = _daily_key(widget_id)
        count = client.incr(key)
        if count == 1:
            client.expire(key, 172800)  # 2 days — outlives any timezone rollover
        return int(count)
    except Exception as e:
        logger.warning(f"[Widget] daily counter increment failed: {e}")
        return 0


# ── Session lifecycle ─────────────────────────────────────────────────────

def start_session(public_key: str, origin: str) -> Dict[str, Any]:
    """Validate a widget and issue a visitor token.

    Every rejection here is deliberately generic to the caller — an anonymous
    endpoint should not confirm which public keys exist.
    """
    if not settings.WIDGET_ENABLED:
        raise WidgetError("The assistant is unavailable right now.", 503, "widget_disabled")

    config = get_widget_by_public_key(public_key)
    if not config or not config.get("enabled"):
        raise WidgetError("The assistant is unavailable right now.", 404, "widget_not_found")

    if not origin_allowed(config, origin):
        logger.info(f"[Widget] origin rejected for {config['id']}: {origin!r}")
        raise WidgetError("This assistant is not enabled for this site.", 403, "origin_not_allowed")

    owner_id = config["user_id"]

    # Owner gate: a lapsed Pro subscription must take the widget down, or the
    # feature keeps serving after the customer stops paying for it.
    from app.services.user_service import get_user_profile, get_paid_credits
    from app.services.access_control import can_access, Service
    try:
        owner_profile = get_user_profile(owner_id)
    except Exception:
        owner_profile = {"subscription_tier": "free"}
    if not can_access(owner_profile, Service.WEBSITE_ASSISTANT):
        raise WidgetError("The assistant is unavailable right now.", 403, "owner_not_entitled")

    # Cheap early rejections, so the widget can show an honest state instead of
    # failing after the visitor has typed a question.
    if get_daily_count(config["id"]) >= int(config.get("daily_conversation_cap") or 0):
        raise WidgetError("The assistant has reached today's limit.", 429, "daily_cap_reached")

    if get_paid_credits(owner_id) < settings.WIDGET_CHAT_CREDITS_PER_SESSION:
        raise WidgetError("The assistant is unavailable right now.", 402, "owner_no_credits")

    token, visitor_id = mint_visitor_token(config["id"], origin)
    greeting = _greeting_for(config["profile_id"])

    client = get_redis_client()
    client.hset(f"{SESSION_PREFIX}{visitor_id}", mapping={
        "widget_id": config["id"],
        "owner_id": owner_id,
        "profile_id": config["profile_id"],
        "started_at": str(_now()),
        "last_seen": str(_now()),
        "messages": "0",
        "billed": "0",
        "origin": origin or "",
    })
    client.expire(f"{SESSION_PREFIX}{visitor_id}", settings.WIDGET_SESSION_TTL_SEC)

    # Seed the greeting as the assistant's first turn.
    #
    # The widget renders the greeting the moment the panel opens, so from the
    # visitor's side the assistant has already spoken. Without this the model
    # sees an EMPTY history, concludes it has not greeted yet, and the persona's
    # "use the Greeting for your very first reply" instruction fires on the
    # answer to the visitor's opening message — so the greeting appears twice.
    if greeting:
        _append_history(visitor_id, "assistant", greeting)

    return {
        "token": token,
        "session_ttl_seconds": settings.WIDGET_SESSION_TTL_SEC,
        "greeting": greeting,
        "mode": widget_mode(config),
        "voice_available": voice_capacity(config)["available"],
        "stores_conversations": bool(config.get("store_conversations")),
        "theme": config.get("theme") or {},
    }


def _owner_timezone(config: Dict[str, Any], owner_id: str = "") -> str:
    """The business's own timezone, for resolving "tomorrow at 2".

    An explicit per-widget value on the theme blob still wins — a business may
    genuinely want its public widget quoting a different zone from its own
    dashboard. What changed is the fallback: this used to return "UTC" when
    the theme said nothing, and nothing ever wrote to the theme, so every
    widget in existence resolved times in UTC. It now falls back to the
    owner's profile, which is the one place the timezone is actually kept.
    """
    try:
        tz = ((config.get("theme") or {}).get("timezone") or "").strip()
        if tz:
            return tz
    except Exception:
        pass
    if not owner_id:
        return "UTC"
    try:
        from app.services.user_service import get_user_profile
        from app.services.timezone_service import business_timezone
        return business_timezone(get_user_profile(owner_id))
    except Exception as e:
        logger.warning(f"[Widget] could not read the owner's timezone: {e}")
        return "UTC"


def _greeting_for(profile_id: str) -> str:
    """The owner's configured voice_greeting, reused as the widget's opener."""
    try:
        from app.services.supabase_client import get_supabase_client
        res = (
            get_supabase_client()
            .from_("assistant_knowledge")
            .select("content")
            .eq("profile_id", profile_id)
            .eq("section", "voice_greeting")
            .limit(1)
            .execute()
        )
        rows = getattr(res, "data", None) or []
        if rows and (rows[0].get("content") or "").strip():
            return rows[0]["content"].strip()[:400]
    except Exception as e:
        logger.warning(f"[Widget] greeting fetch failed: {e}")
    return "Hi! How can I help you today?"


def _load_session(visitor_id: str) -> Optional[Dict[str, str]]:
    raw = get_redis_client().hgetall(f"{SESSION_PREFIX}{visitor_id}")
    return _decode(raw) if raw else None


def _load_history(visitor_id: str) -> List[Dict[str, str]]:
    try:
        return [
            json.loads(r.decode() if isinstance(r, bytes) else r)
            for r in get_redis_client().lrange(f"{HISTORY_PREFIX}{visitor_id}", 0, -1)
        ]
    except Exception:
        return []


def _append_history(visitor_id: str, role: str, text: str) -> None:
    try:
        client = get_redis_client()
        key = f"{HISTORY_PREFIX}{visitor_id}"
        client.rpush(key, json.dumps({"role": role, "text": text}))
        client.expire(key, settings.WIDGET_SESSION_TTL_SEC)
    except Exception as e:
        logger.warning(f"[Widget] history append failed: {e}")


async def run_chat_turn(token: str, message: str, origin: str) -> Dict[str, Any]:
    """One visitor message -> one assistant reply."""
    from app.services import voice_agent_service as va
    from app.services.rate_limit_service import check_rate_limit

    payload = verify_visitor_token(token)
    if not payload:
        raise WidgetError("Your session expired. Please refresh and try again.", 401, "invalid_token")

    visitor_id = payload["v"]
    widget_id = payload["w"]

    # The token is bound to the origin it was minted for, so a token lifted from
    # one site cannot be replayed from another.
    if (payload.get("o") or "").rstrip("/").lower() != (origin or "").rstrip("/").lower():
        raise WidgetError("This assistant is not enabled for this site.", 403, "origin_mismatch")

    text = (message or "").strip()
    if not text:
        raise WidgetError("Please type a message.", 422, "empty_message")
    if len(text) > settings.WIDGET_MAX_MESSAGE_CHARS:
        raise WidgetError("That message is too long.", 413, "message_too_long")

    session = _load_session(visitor_id)
    if not session:
        raise WidgetError("Your session expired. Please refresh and try again.", 401, "session_expired")

    if not check_rate_limit(visitor_id, "widget_msg", settings.WIDGET_MSGS_PER_MIN, window_sec=60):
        raise WidgetError("You're sending messages too quickly. Please wait a moment.", 429, "rate_limited")

    sent = int(session.get("messages") or 0)
    if sent >= settings.WIDGET_MAX_MESSAGES_PER_SESSION:
        raise WidgetError("This conversation has reached its limit.", 429, "session_message_cap")

    config = get_widget_by_id(widget_id)
    if not config or not config.get("enabled"):
        raise WidgetError("The assistant is unavailable right now.", 404, "widget_not_found")

    owner_id = session.get("owner_id") or config["user_id"]

    # A signed visitor token must not preserve publishing access after the
    # owner's subscription lapses or is downgraded.
    from app.services.access_control import can_access, Service
    from app.services.user_service import get_user_profile
    if not can_access(get_user_profile(owner_id), Service.WEBSITE_ASSISTANT):
        raise WidgetError("The assistant is unavailable right now.", 403, "owner_not_entitled")

    # A voice-only widget still accepts typed turns, deliberately. The widget
    # falls back to the text box when a visitor's microphone is blocked or
    # missing, and refusing here would turn a denied permission into a dead
    # assistant with no way to reach the business. The mode decides what is
    # OFFERED; it is not an access control, and there is nothing to protect —
    # the same assistant answers either way, billed the same.

    # Bill on the FIRST reply, not on open. Do the cap/credit checks here too:
    # this is the moment the conversation actually starts costing the owner.
    first_reply = session.get("billed") != "1"
    if first_reply:
        if get_daily_count(widget_id) >= int(config.get("daily_conversation_cap") or 0):
            raise WidgetError("The assistant has reached today's limit.", 429, "daily_cap_reached")
        from app.services.user_service import get_paid_credits
        if get_paid_credits(owner_id) < settings.WIDGET_CHAT_CREDITS_PER_SESSION:
            raise WidgetError("The assistant is unavailable right now.", 402, "owner_no_credits")

    persona = await va.get_persona(
        session.get("profile_id") or config.get("profile_id"),
        max_chars=settings.WIDGET_PERSONA_MAX_CHARS,
    )
    history = _load_history(visitor_id)

    # Tools run as the WIDGET OWNER, never as the visitor: user_id comes from
    # the session we minted, so a stranger cannot steer a lookup at another
    # account no matter what they type.
    from app.services.voice_tools import ToolContext
    tool_context = ToolContext(
        user_id=owner_id,
        profile_id=session.get("profile_id") or config.get("profile_id"),
        timezone=_owner_timezone(config, owner_id),
        channel=va.CHAT_CHANNEL,
        surface="widget",
    )

    reply = await va.generate_reply(
        text, history, persona,
        user_name="",  # a visitor is a stranger — never guess at their name
        channel=va.CHAT_CHANNEL,
        tool_context=tool_context,
    )
    if not reply:
        # generate_reply swallows its cause and returns "", so ask the pool
        # whether we are simply saturated. "We're busy, try again shortly" is a
        # true and recoverable thing to tell a stranger on a customer's website;
        # "something went wrong" reads as a broken product and they leave.
        # Slight race (capacity may recover in between) only ever costs us the
        # generic message, never a wrong one.
        try:
            from app.services.ollama_key_pool import get_ollama_key_pool
            at_capacity = not get_ollama_key_pool().has_capacity()
        except Exception:  # noqa: BLE001 — never let the diagnosis break the reply path
            at_capacity = False
        if at_capacity:
            logger.warning("[Widget] turn refused — Ollama pool saturated")
            raise WidgetError(
                "We're handling a lot of requests right now — please try again "
                "in a moment.", 429, "at_capacity")
        raise WidgetError("Sorry — something went wrong. Please try again.", 502, "generation_failed")

    # Did the assistant decide the conversation is over? Markers are stripped
    # here so they never reach the visitor's screen. Two steps: it must first
    # ask whether there is anything else, and may only close after the visitor
    # says there isn't — `wrap_asked` on the session is that memory, so the
    # check-in is guaranteed rather than left to the model to remember.
    reply, wrap_asked, ended = va.split_end_signal(
        reply, already_asked=session.get("wrap_asked") == "1", user_text=text,
    )
    if not reply:
        # Marker with no farewell around it — say something rather than nothing.
        reply = "Thanks for chatting. Have a great day!"

    _append_history(visitor_id, "user", text)
    _append_history(visitor_id, "assistant", reply)

    client = get_redis_client()
    client.hset(f"{SESSION_PREFIX}{visitor_id}", mapping={
        "messages": str(sent + 1),
        "last_seen": str(_now()),
        # Step 1 of the close. Resets to "0" on any turn without a marker, so a
        # visitor who says "actually, one more thing" gets a fresh check-in
        # before the assistant may close.
        "wrap_asked": "1" if wrap_asked else "0",
    })
    client.expire(f"{SESSION_PREFIX}{visitor_id}", settings.WIDGET_SESSION_TTL_SEC)

    credits_charged = 0.0
    if first_reply:
        credits_charged = _bill_conversation(owner_id, widget_id, visitor_id)

    _bump_stats(
        widget_id,
        messages=1,
        conversations=1 if first_reply else 0,
        unanswered=1 if _looks_unanswered(reply) else 0,
        credits=credits_charged,
    )

    if ended:
        # Close for real — persist the transcript if the owner opted in, and
        # stop the idle sweep from nudging a conversation that is over.
        # Deliberately AFTER billing and stats so a hang-up still counts as the
        # conversation it was.
        try:
            close_session(visitor_id)
        except Exception as e:  # noqa: BLE001 — never fail a delivered reply
            logger.warning(f"[Widget] assistant-initiated close failed (swallowed): {e}")
        logger.info(f"[Widget] assistant ended the conversation for visitor {visitor_id[:8]}")

    return {
        "reply": reply,
        'sources':tool_context.extra.get('knowledge_sources',[]),
        "messages_remaining": max(0, settings.WIDGET_MAX_MESSAGES_PER_SESSION - (sent + 1)),
        # The widget uses this to show the farewell, then disable the composer
        # instead of leaving a dead input box that 401s on the next message.
        "ended": ended,
    }


def _bill_conversation(owner_id: str, widget_id: str, visitor_id: str) -> float:
    """Charge the owner for one conversation, exactly once.

    Marked billed BEFORE the charge so a failure inside consume_* cannot be
    retried into a double charge by the visitor's next message.
    """
    amount = float(settings.WIDGET_CHAT_CREDITS_PER_SESSION)
    if amount <= 0:
        return 0.0
    try:
        client = get_redis_client()
        # HSETNX-style claim: only the first caller flips 0 -> 1.
        if not client.hsetnx(f"{SESSION_PREFIX}{visitor_id}", "billed_lock", "1"):
            return 0.0
        client.hset(f"{SESSION_PREFIX}{visitor_id}", "billed", "1")
    except Exception as e:
        logger.warning(f"[Widget] bill claim failed for {visitor_id}: {e}")
        return 0.0

    _increment_daily(widget_id)
    try:
        from app.services.user_service import consume_transcription_credit
        consume_transcription_credit(owner_id, amount=amount)
        return amount
    except Exception as e:
        logger.error(f"[Widget] credit charge FAILED for owner {owner_id}: {e}")
        return 0.0


def _looks_unanswered(reply: str) -> bool:
    low = (reply or "").lower()
    return any(marker in low for marker in _UNANSWERED_MARKERS)


def _bump_stats(widget_id: str, *, messages=0, conversations=0, unanswered=0,
                voice_seconds=0, credits=0.0) -> None:
    """Increment the day's aggregate counters. Content-free and best-effort —
    a stats failure must never break a live conversation."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        day = _today()
        existing = (
            client.from_("widget_daily_stats")
            .select("*")
            .eq("widget_id", widget_id)
            .eq("day", day)
            .limit(1)
            .execute()
        )
        rows = getattr(existing, "data", None) or []
        if rows:
            row = rows[0]
            client.from_("widget_daily_stats").update({
                "conversations": (row.get("conversations") or 0) + conversations,
                "messages": (row.get("messages") or 0) + messages,
                "unanswered": (row.get("unanswered") or 0) + unanswered,
                "voice_seconds": (row.get("voice_seconds") or 0) + voice_seconds,
                "credits_used": float(row.get("credits_used") or 0) + credits,
            }).eq("widget_id", widget_id).eq("day", day).execute()
        else:
            client.from_("widget_daily_stats").insert({
                "widget_id": widget_id, "day": day,
                "conversations": conversations, "messages": messages,
                "unanswered": unanswered, "voice_seconds": voice_seconds,
                "credits_used": credits,
            }).execute()
    except Exception as e:
        logger.warning(f"[Widget] stats bump failed (ignored): {e}")


# ── Ending a conversation ─────────────────────────────────────────────────

def close_session(visitor_id: str) -> Dict[str, Any]:
    """Finalize a conversation: optionally persist it, then delete all traces.

    Called by the widget's unload beacon and by the sweep. Idempotent.
    """
    session = _load_session(visitor_id)
    if not session:
        return {"closed": False}

    widget_id = session.get("widget_id", "")
    stored = False
    config = get_widget_by_id(widget_id) if widget_id else None

    if config and config.get("store_conversations"):
        history = _load_history(visitor_id)
        if any(t.get("role") == "user" for t in history):
            stored = _store_conversation(session, history)

    client = get_redis_client()
    client.delete(f"{SESSION_PREFIX}{visitor_id}")
    client.delete(f"{HISTORY_PREFIX}{visitor_id}")
    return {"closed": True, "stored": stored}


def _store_conversation(session: Dict[str, str], history: List[Dict[str, str]]) -> bool:
    """Persist a widget conversation — ONLY when the owner opted in.

    Written in the same shape as a voice_ai transcript (role/start/end/text) so
    it lands in the owner's existing Transcripts view with no new UI.
    """
    try:
        started = float(session.get("started_at") or _now())
        turns = [
            {"role": t.get("role", "user"), "start": 0.0, "end": 0.0, "text": t.get("text", "")}
            for t in history
        ]
        from app.services import voice_agent_service as va
        va.save_voice_ai_transcript(
            user_id=session["owner_id"],
            session_id=f"widget-{secrets.token_hex(8)}",
            turns=turns,
            duration_seconds=max(0.0, _now() - started),
            credits_used=float(session.get("billed") == "1") * float(settings.WIDGET_CHAT_CREDITS_PER_SESSION),
            # Stored separately from the owner's own spoken sessions: this is a
            # STRANGER on their website, and mixing the two in Transcripts makes
            # "what did my customers ask?" impossible to answer at a glance.
            source_type="widget_chat",
            title_prefix="Website chat",
        )
        return True
    except Exception as e:
        logger.error(f"[Widget] conversation store failed: {e}")
        return False


def sweep_stale_widget_sessions() -> int:
    """Close conversations idle past STALE_GRACE_SEC.

    A chat visitor closes the tab rather than clicking anything, so this — not
    the client — is the reliable end-of-session signal. Mirrors
    voice_api_service.sweep_stale_voice_api_sessions.
    """
    closed = 0
    try:
        client = get_redis_client()
        now = _now()
        for key in client.scan_iter(match=f"{SESSION_PREFIX}*", count=100):
            key_s = key.decode() if isinstance(key, bytes) else key
            visitor_id = key_s.split(SESSION_PREFIX, 1)[-1]
            session = _load_session(visitor_id)
            if not session:
                continue
            try:
                last_seen = float(session.get("last_seen") or session.get("started_at") or 0)
            except (TypeError, ValueError):
                last_seen = 0
            if last_seen and (now - last_seen) < STALE_GRACE_SEC:
                continue
            try:
                if close_session(visitor_id).get("closed"):
                    closed += 1
            except Exception as e:
                logger.warning(f"[WidgetSweep] close failed for {visitor_id}: {e}")
    except Exception as e:
        logger.warning(f"[WidgetSweep] sweep error: {e}")
    return closed


# ── Owner-facing config management ────────────────────────────────────────

def generate_public_key() -> str:
    return f"wgt_live_{secrets.token_urlsafe(16)}"


def list_widgets(user_id: str) -> List[Dict[str, Any]]:
    try:
        from app.services.supabase_client import get_supabase_client
        res = (
            get_supabase_client()
            .from_("widget_configs")
            .select("*")
            .eq("user_id", user_id)
            .execute()
        )
        return getattr(res, "data", None) or []
    except Exception as e:
        logger.warning(f"[Widget] list failed: {e}")
        return []


def create_widget(user_id: str, profile_id: str) -> Dict[str, Any]:
    from app.services.supabase_client import get_supabase_client
    row = {
        "user_id": user_id,
        "profile_id": profile_id,
        "public_key": generate_public_key(),
        "daily_conversation_cap": settings.WIDGET_DEFAULT_DAILY_CAP,
    }
    res = get_supabase_client().from_("widget_configs").insert(row).execute()
    data = getattr(res, "data", None) or []
    return data[0] if data else row


def update_widget(user_id: str, widget_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    """Owner-scoped update. Only whitelisted fields — user_id, profile_id and
    public_key are never caller-settable."""
    allowed = {
        "enabled", "allowed_origins", "voice_enabled", "store_conversations",
        "daily_conversation_cap", "voice_daily_cap", "theme", "mode",
    }
    patch = {k: v for k, v in (fields or {}).items() if k in allowed}
    if "mode" in patch:
        if patch["mode"] not in WIDGET_MODES:
            raise WidgetError("Unknown mode.", 400, "bad_mode")
        # ONE place writes both, so they cannot drift.
        patch["voice_enabled"] = patch["mode"] != "chat"
    if not patch:
        raise WidgetError("Nothing to update.", 400, "no_fields")
    patch["updated_at"] = datetime.now(timezone.utc).isoformat()

    from app.services.supabase_client import get_supabase_client
    res = (
        get_supabase_client()
        .from_("widget_configs")
        .update(patch)
        .eq("id", widget_id)
        .eq("user_id", user_id)  # ownership is enforced in the WHERE, not read-then-write
        .execute()
    )
    data = getattr(res, "data", None) or []
    if not data:
        raise WidgetError("Widget not found.", 404, "widget_not_found")
    return data[0]


def rotate_public_key(user_id: str, widget_id: str) -> Dict[str, Any]:
    from app.services.supabase_client import get_supabase_client
    res = (
        get_supabase_client()
        .from_("widget_configs")
        .update({"public_key": generate_public_key(),
                 "updated_at": datetime.now(timezone.utc).isoformat()})
        .eq("id", widget_id)
        .eq("user_id", user_id)
        .execute()
    )
    data = getattr(res, "data", None) or []
    if not data:
        raise WidgetError("Widget not found.", 404, "widget_not_found")
    return data[0]


def delete_widget(user_id: str, widget_id: str) -> None:
    from app.services.supabase_client import get_supabase_client
    (
        get_supabase_client()
        .from_("widget_configs")
        .delete()
        .eq("id", widget_id)
        .eq("user_id", user_id)
        .execute()
    )


def get_widget_stats(user_id: str, widget_id: str, days: int = 30) -> List[Dict[str, Any]]:
    """Aggregate day rows for the owner's dashboard. Ownership is checked first
    so one customer cannot read another's numbers by guessing a widget id."""
    config = get_widget_by_id(widget_id)
    if not config or config.get("user_id") != user_id:
        raise WidgetError("Widget not found.", 404, "widget_not_found")
    try:
        from app.services.supabase_client import get_supabase_client
        res = (
            get_supabase_client()
            .from_("widget_daily_stats")
            .select("*")
            .eq("widget_id", widget_id)
            .order("day", desc=True)
            .limit(days)
            .execute()
        )
        return getattr(res, "data", None) or []
    except Exception as e:
        logger.warning(f"[Widget] stats fetch failed: {e}")
        return []


# ── Voice lane ────────────────────────────────────────────────────────────
# Voice is capped SEPARATELY from chat because the two cost wildly different
# amounts: a text chat is one Ollama call, a spoken one holds an AssemblyAI
# streaming session and pays Orpheus per character. See migration 25.

VOICE_DAILY_PREFIX = "widget:vdaily:"


def _voice_daily_key(widget_id: str) -> str:
    return f"{VOICE_DAILY_PREFIX}{widget_id}:{_today()}"


def get_voice_daily_count(widget_id: str) -> int:
    try:
        raw = get_redis_client().get(_voice_daily_key(widget_id))
        return int(raw) if raw else 0
    except Exception:
        return 0


def increment_voice_daily(widget_id: str) -> int:
    try:
        client = get_redis_client()
        key = _voice_daily_key(widget_id)
        count = client.incr(key)
        if count == 1:
            client.expire(key, 172800)
        return int(count)
    except Exception as e:
        logger.warning(f"[Widget] voice daily counter failed: {e}")
        return 0


def voice_capacity(config: Dict[str, Any]) -> Dict[str, Any]:
    """Can a visitor start a spoken conversation right now, and if not, why?

    Answered BEFORE the mic button is drawn so the widget can show an honest
    disabled state. Offering a button that fails on click is worse than not
    offering it — and chat always remains available underneath, which is the
    whole reason voice is allowed to be unavailable at all.
    """
    from app.services import voice_agent_service as va

    # `mode` is authoritative; voice_enabled is legacy and kept in step by the
    # update path only so anything still reading it stays correct.
    if widget_mode(config) == "chat":
        return {"available": False, "reason": "off"}

    cap = int(config.get("voice_daily_cap") or 0)
    if cap and get_voice_daily_count(config["id"]) >= cap:
        return {"available": False, "reason": "daily_cap"}

    # Voice shares the AssemblyAI streaming pool with Live Transcript, so a busy
    # platform must not let widget visitors starve paying users mid-session.
    if va.get_active_voice_count() >= settings.MAX_VOICE_SESSIONS:
        return {"available": False, "reason": "busy"}

    return {"available": True, "reason": ""}


def start_voice_session(token: str, origin: str) -> Dict[str, Any]:
    """Validate a visitor token for the voice WebSocket.

    Re-checks EVERYTHING rather than trusting the chat session that minted the
    token: the owner may have run out of credits, hit the cap, or switched voice
    off in the minutes since the panel opened.
    """
    payload = verify_visitor_token(token)
    if not payload:
        raise WidgetError("Your session expired. Please refresh and try again.", 401, "invalid_token")

    if (payload.get("o") or "").rstrip("/").lower() != (origin or "").rstrip("/").lower():
        raise WidgetError("This assistant is not enabled for this site.", 403, "origin_mismatch")

    session = _load_session(payload["v"])
    if not session:
        raise WidgetError("Your session expired. Please refresh and try again.", 401, "session_expired")

    config = get_widget_by_id(payload["w"])
    if not config or not config.get("enabled"):
        raise WidgetError("The assistant is unavailable right now.", 404, "widget_not_found")

    capacity = voice_capacity(config)
    if not capacity["available"]:
        raise WidgetError("Voice isn't available right now — please keep typing.",
                          409, f"voice_{capacity['reason']}")

    owner_id = session.get("owner_id") or config["user_id"]
    from app.services.user_service import get_paid_credits
    if get_paid_credits(owner_id) < settings.VOICE_AGENT_CREDITS_PER_BLOCK:
        raise WidgetError("Voice isn't available right now — please keep typing.",
                          402, "owner_no_credits")

    return {
        "visitor_id": payload["v"],
        "widget_id": config["id"],
        "owner_id": owner_id,
        "profile_id": session.get("profile_id") or config.get("profile_id"),
        "config": config,
        "session": session,
    }


def finish_voice_session(widget_id: str, owner_id: str, turns: List[Dict],
                         duration_seconds: float) -> float:
    """Bill and record a finished spoken conversation.

    Billed at the VOICE rate (12 credits per started 3-minute block), not the
    flat 1-credit chat rate — a spoken minute genuinely costs several times a
    typed one. Empty-session guard matches every other path: no user turns
    means no charge.
    """
    import math

    if not any(t.get("role") == "user" for t in turns):
        logger.info(f"[WidgetVoice] session ended EMPTY — no charge for widget {widget_id}")
        return 0.0

    credits = 0.0
    try:
        block = max(1, settings.VOICE_AGENT_BLOCK_MINUTES)
        blocks = max(1, math.ceil((duration_seconds / 60.0) / block))
        credits = float(blocks * settings.VOICE_AGENT_CREDITS_PER_BLOCK)
        from app.services.user_service import consume_transcription_credit
        consume_transcription_credit(owner_id, amount=credits)
    except Exception as e:
        logger.warning(f"[WidgetVoice] credit metering failed: {e}")

    increment_voice_daily(widget_id)
    _bump_stats(widget_id, conversations=1, voice_seconds=int(duration_seconds),
                messages=sum(1 for t in turns if t.get("role") == "user"),
                credits=credits)
    try:
        from app.services.supabase_client import get_supabase_client
        day = _today()
        existing = (
            get_supabase_client().from_("widget_daily_stats").select("voice_conversations")
            .eq("widget_id", widget_id).eq("day", day).limit(1).execute()
        )
        rows = getattr(existing, "data", None) or []
        current = (rows[0].get("voice_conversations") or 0) if rows else 0
        (
            get_supabase_client().from_("widget_daily_stats")
            .update({"voice_conversations": current + 1})
            .eq("widget_id", widget_id).eq("day", day).execute()
        )
    except Exception:
        pass

    return credits
