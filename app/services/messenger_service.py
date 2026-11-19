"""Facebook Messenger — the same assistant, delivered by Meta.

A THIRD SURFACE, not a new product. The persona, the capability boundary, the
ungrounded-phone guard, the answer-owed retry, the booking tools and the credit
ceilings are all the ones the website widget already uses; `surface="messenger"`
is the only thing the assistant is told about the difference.

What is genuinely new is small: resolving a Page id to an owner, keeping a
conversation in Redis keyed by Meta's per-page user id, and handing the reply
to the Send API instead of returning it in an HTTP response.

THREE THINGS HERE EXIST BECAUSE META BEHAVES A CERTAIN WAY, and each one is a
real outage if it is missing:

  echoes        Every message we SEND is delivered back to us with
                is_echo=true. Answer those and the assistant talks to itself
                forever, spending the owner's credits on both sides.
  retries       Meta redelivers anything not acknowledged within a few
                seconds, so the webhook must return 200 immediately and the
                work must happen after. Message ids are held in Redis to make
                a redelivery a no-op rather than a second charge.
  the 24h rule  A business may reply freely only within 24 hours of the
                visitor's last message. Nothing here needs to enforce it —
                every reply is a direct answer — but it is why the session TTL
                is 24h and not longer.

Voice notes are transcribed and answered in TEXT. Messenger has no live voice
channel; audio replies were considered and cut.
"""
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from app.config import settings
from app.services import redis_service
from app.services import voice_agent_service as va

logger = logging.getLogger(__name__)

SESSION_PREFIX = "msgr:sess:"
HISTORY_PREFIX = "msgr:hist:"
DAILY_PREFIX = "msgr:daily:"
SEEN_PREFIX = "msgr:seen:"

GRAPH = "https://graph.facebook.com"

# How long a delivered message id is remembered. Meta's retry window is minutes,
# not hours; a day is generous and costs a handful of tiny keys.
SEEN_TTL_SEC = 86400

# Quiet for this long and a conversation is treated as finished. A Messenger
# visitor never says goodbye, they just stop replying.
STALE_GRACE_SEC = 900


def _redis():
    return redis_service.get_redis_client()


def _auth(token: str) -> Dict[str, str]:
    """Send the token as a header, never as a query parameter.

    httpx logs the request URL at INFO, so ?access_token=... wrote a live Page
    credential into the container logs on every single call — and Docker keeps
    those for 60MB. Graph accepts a bearer header and it never reaches a log.
    """
    return {"Authorization": f"Bearer {token}"}


class MessengerError(Exception):
    def __init__(self, message: str, code: str = "messenger_error"):
        super().__init__(message)
        self.code = code


# ── Page → owner ──────────────────────────────────────────────────────────

def page_owner(page_id: str) -> Optional[Dict[str, Any]]:
    """Which account answers for this Page? None if nobody, or it is switched off."""
    if not page_id:
        return None
    try:
        from app.services.supabase_client import get_supabase_client
        rows = (get_supabase_client().from_("messenger_pages")
                .select("*").eq("page_id", str(page_id)).eq("enabled", True)
                .limit(1).execute().data) or []
        return rows[0] if rows else None
    except Exception as e:
        logger.warning(f"[Messenger] page lookup failed for {page_id}: {e}")
        return None


def page_access_token(user_id: str, page_id: str) -> str:
    """The Page's own token, from the encrypted connection blob.

    Stored per Page rather than per account: one customer may connect several
    Pages, and each carries a different token.
    """
    try:
        from app.services.connection_service import get_connection
        from app.services.secret_box import decrypt_dict
        conn = get_connection(user_id, "facebook")
        if not conn:
            return ""
        secrets = decrypt_dict(conn["secret_ciphertext"]) or {}
        return (secrets.get("pages") or {}).get(str(page_id), "")
    except Exception as e:
        logger.warning(f"[Messenger] token lookup failed for page {page_id}: {e}")
        return ""


# ── conversation memory ───────────────────────────────────────────────────
# Keyed by (page, sender). Meta issues a Page-Scoped ID, so the same human
# talking to two different customers of ours is two unrelated conversations —
# which is the correct privacy posture and needs no work to achieve.

def _thread_key(prefix: str, page_id: str, psid: str) -> str:
    return f"{prefix}{page_id}:{psid}"


def _load_session(page_id: str, psid: str) -> Dict[str, str]:
    try:
        raw = _redis().hgetall(_thread_key(SESSION_PREFIX, page_id, psid)) or {}
        return {(k.decode() if isinstance(k, bytes) else k):
                (v.decode() if isinstance(v, bytes) else v) for k, v in raw.items()}
    except Exception:
        return {}


def _save_session(page_id: str, psid: str, fields: Dict[str, str]) -> None:
    try:
        key = _thread_key(SESSION_PREFIX, page_id, psid)
        client = _redis()
        client.hset(key, mapping=fields)
        client.expire(key, settings.MESSENGER_SESSION_TTL_SEC)
    except Exception as e:
        logger.warning(f"[Messenger] session write failed: {e}")


def _load_history(page_id: str, psid: str) -> List[Dict[str, str]]:
    try:
        key = _thread_key(HISTORY_PREFIX, page_id, psid)
        return [json.loads(x) for x in (_redis().lrange(key, -20, -1) or [])]
    except Exception:
        return []


def _append_history(page_id: str, psid: str, role: str, text: str) -> None:
    try:
        key = _thread_key(HISTORY_PREFIX, page_id, psid)
        client = _redis()
        client.rpush(key, json.dumps({"role": role, "text": text}))
        client.ltrim(key, -40, -1)
        client.expire(key, settings.MESSENGER_SESSION_TTL_SEC)
    except Exception as e:
        logger.warning(f"[Messenger] history write failed: {e}")


def already_handled(message_id: str) -> bool:
    """True if this exact message was already processed.

    Meta redelivers anything it does not see acknowledged in time, and a slow
    Ollama reply is easily slow enough. Without this the visitor gets the same
    answer twice and the owner is charged twice.
    """
    if not message_id:
        return False
    try:
        # SET NX returns None when the key already exists.
        return not _redis().set(f"{SEEN_PREFIX}{message_id}", "1",
                                nx=True, ex=SEEN_TTL_SEC)
    except Exception:
        return False        # fail OPEN: answering twice beats never answering


def _daily_count(page_id: str) -> int:
    try:
        raw = _redis().get(f"{DAILY_PREFIX}{page_id}:"
                           f"{datetime.now(timezone.utc):%Y-%m-%d}")
        return int(raw or 0)
    except Exception:
        return 0


def _increment_daily(page_id: str) -> None:
    try:
        key = f"{DAILY_PREFIX}{page_id}:{datetime.now(timezone.utc):%Y-%m-%d}"
        client = _redis()
        client.incr(key)
        client.expire(key, 172800)
    except Exception as e:
        logger.warning(f"[Messenger] daily counter failed: {e}")


# ── talking to Meta ───────────────────────────────────────────────────────

def send_text(page_id: str, token: str, psid: str, text: str) -> bool:
    """Deliver one reply. Long answers are split — Messenger hard-caps a
    message at 2000 characters and rejects anything longer outright."""
    if not (token and psid and text):
        return False
    chunks = [text[i:i + settings.MESSENGER_SEND_LIMIT]
              for i in range(0, len(text), settings.MESSENGER_SEND_LIMIT)] or [text]
    ok = True
    for chunk in chunks:
        try:
            with httpx.Client(timeout=10) as client:
                r = client.post(
                    f"{GRAPH}/{settings.FACEBOOK_GRAPH_VERSION}/me/messages",
                    headers=_auth(token),
                    json={"recipient": {"id": psid},
                          "messaging_type": "RESPONSE",
                          "message": {"text": chunk}},
                )
            if r.status_code != 200:
                ok = False
                logger.warning(f"[Messenger] send failed {r.status_code}: {r.text[:200]}")
                _record_error(page_id, f"send {r.status_code}: {r.text[:120]}")
        except Exception as e:
            ok = False
            logger.warning(f"[Messenger] send raised: {e}")
    return ok


def mark_seen_and_typing(token: str, psid: str) -> None:
    """Read receipt + typing dots. Cosmetic, and deliberately best-effort: a
    real reply takes a few seconds and silence reads as a dead page."""
    for action in ("mark_seen", "typing_on"):
        try:
            with httpx.Client(timeout=5) as client:
                client.post(f"{GRAPH}/{settings.FACEBOOK_GRAPH_VERSION}/me/messages",
                            headers=_auth(token),
                            json={"recipient": {"id": psid}, "sender_action": action})
        except Exception:
            pass


def _record_error(page_id: str, message: str) -> None:
    try:
        from app.services.supabase_client import get_supabase_client
        get_supabase_client().from_("messenger_pages").update(
            {"last_error": message[:300]}).eq("page_id", str(page_id)).execute()
    except Exception:
        pass


# ── reading what arrived ──────────────────────────────────────────────────

def extract_messages(payload: Dict[str, Any]) -> List[Dict[str, str]]:
    """Flatten Meta's envelope into the handful of fields we act on.

    ECHOES ARE DROPPED HERE. Every message the Page sends is delivered back
    with is_echo=true, so treating them as input makes the assistant reply to
    itself indefinitely — on the owner's credits, in public, on their Page.
    """
    out: List[Dict[str, str]] = []
    for entry in (payload.get("entry") or []):
        page_id = str(entry.get("id") or "")
        for event in (entry.get("messaging") or []):
            message = event.get("message") or {}
            if message.get("is_echo"):
                continue
            psid = str((event.get("sender") or {}).get("id") or "")
            if not (page_id and psid):
                continue
            text = (message.get("text") or "").strip()
            audio = ""
            for att in (message.get("attachments") or []):
                if att.get("type") == "audio":
                    audio = ((att.get("payload") or {}).get("url") or "")
                    break
            if not text and not audio:
                continue        # sticker, image, reaction — nothing to answer
            out.append({"page_id": page_id, "psid": psid,
                        "mid": str(message.get("mid") or ""),
                        "text": text, "audio_url": audio})
    return out


def transcribe_voice_note(url: str) -> str:
    """A voice note becomes text, then it is an ordinary message.

    Worth doing precisely because most Messenger bots ignore voice notes
    entirely, and transcription is the thing this product is already good at.
    The reply goes back as text — Messenger has no live voice channel.
    """
    if not url:
        return ""
    import os
    import tempfile
    path = ""
    try:
        with httpx.Client(timeout=30, follow_redirects=True) as client:
            audio = client.get(url).content
        if not audio:
            return ""
        # transcribe_audio takes a PATH, not bytes, and hands back timed
        # segments rather than a string — it was built for building a timeline
        # across chunks. A voice note is one short clip, so the segments are
        # simply joined.
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as fh:
            fh.write(audio)
            path = fh.name
        from app.services.groq_whisper import GroqWhisperService
        segments = GroqWhisperService().transcribe_audio(path) or []
        return " ".join(str(s.get("text", "")).strip() for s in segments).strip()
    except Exception as e:
        logger.warning(f"[Messenger] voice note transcription failed: {e}")
        return ""
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


# ── the turn ──────────────────────────────────────────────────────────────

async def handle_message(page_id: str, psid: str, text: str, mid: str = "") -> Optional[str]:
    """Answer one message. Returns the reply that was sent, or None.

    Every refusal below is silent on purpose. A stranger on someone's Facebook
    Page should never be shown "owner out of credits" or "daily cap reached" —
    that is the owner's business, and saying nothing lets a human take over the
    thread without the visitor having seen an error from a bot.
    """
    if not settings.MESSENGER_ENABLED:
        return None
    if already_handled(mid):
        logger.info(f"[Messenger] duplicate delivery ignored: {mid}")
        return None

    page = page_owner(page_id)
    if not page:
        logger.info(f"[Messenger] no active connection for page {page_id}")
        return None
    owner_id = page["user_id"]

    # Revalidate on delivery as well as setup; a downgrade cannot keep using
    # a previously connected Page or trigger an outgoing Graph request.
    from app.services.user_service import get_user_profile
    from app.services.access_control import can_access,Service
    owner_profile=get_user_profile(owner_id)
    if not can_access(owner_profile,Service.MESSENGER):
        return None

    text = (text or "").strip()[:settings.MESSENGER_MAX_MESSAGE_CHARS]
    if not text:
        return None

    from app.services.rate_limit_service import check_rate_limit
    if not check_rate_limit(f"{page_id}:{psid}", "messenger_msg",
                            settings.MESSENGER_MSGS_PER_MIN, window_sec=60):
        logger.info(f"[Messenger] rate limited {page_id}:{psid}")
        return None

    session = _load_session(page_id, psid)
    if int(session.get("messages") or 0) >= settings.MESSENGER_MAX_MESSAGES_PER_SESSION:
        logger.info(f"[Messenger] session cap reached {page_id}:{psid}")
        return None

    # Bill on the FIRST reply of a conversation, never on receipt — the same
    # rule the widget uses, so a message the assistant never answers is free.
    first_reply = session.get("billed") != "1"
    if first_reply:
        if _daily_count(page_id) >= settings.MESSENGER_DAILY_CAP:
            logger.info(f"[Messenger] daily cap reached for page {page_id}")
            return None
        from app.services.user_service import get_paid_credits
        if get_paid_credits(owner_id) < settings.MESSENGER_CREDITS_PER_CONVERSATION:
            logger.info(f"[Messenger] owner {owner_id} has no credits")
            return None

    token = page_access_token(owner_id, page_id)
    if not token:
        _record_error(page_id, "no page access token stored — reconnect the Page")
        return None

    mark_seen_and_typing(token, psid)

    profile_id = page.get("profile_id")
    if not profile_id:
        # Same lookup the Voice API uses, rather than a second one that could
        # disagree with it: the account's voice profile, active one first.
        from app.services.voice_api_service import _get_active_voice_profile_id
        profile_id = _get_active_voice_profile_id(owner_id)
    persona = await va.get_persona(profile_id,
                                   max_chars=settings.MESSENGER_PERSONA_MAX_CHARS)

    from app.services.voice_tools import ToolContext
    from app.services.user_service import get_user_profile
    from app.services.timezone_service import business_timezone
    history = _load_history(page_id, psid)

    reply = await va.generate_reply(
        text, history, persona,
        user_name="",          # a Page visitor is a stranger; never guess a name
        channel=va.CHAT_CHANNEL,
        tool_context=ToolContext(
            # Tools run as the PAGE OWNER, never as the visitor — the owner id
            # comes from our own table, never from anything Meta sent.
            user_id=owner_id,
            profile_id=profile_id,
            timezone=business_timezone(get_user_profile(owner_id)),
            channel=va.CHAT_CHANNEL,
            surface="messenger",
        ),
    )
    if not reply:
        logger.warning(f"[Messenger] empty reply for page {page_id}")
        return None

    reply, wrap_asked, _ended = va.split_end_signal(
        reply, already_asked=session.get("wrap_asked") == "1", user_text=text)
    if not reply:
        reply = "Thanks for getting in touch. Have a great day!"

    if not send_text(page_id, token, psid, reply):
        return None            # delivery failed — do not bill or record it

    _append_history(page_id, psid, "user", text)
    _append_history(page_id, psid, "assistant", reply)
    _save_session(page_id, psid, {
        "messages": str(int(session.get("messages") or 0) + 1),
        "wrap_asked": "1" if wrap_asked else "0",
        "billed": "1",
        "last_at": str(int(time.time())),
    })

    if first_reply:
        _increment_daily(page_id)
        try:
            from app.services.user_service import consume_credits
            consume_credits(owner_id, settings.MESSENGER_CREDITS_PER_CONVERSATION,
                            "Messenger conversation")
        except Exception as e:
            # The visitor already has their answer; failing the turn now would
            # only make us look broken. Logged so it is recoverable.
            logger.warning(f"[Messenger] billing failed for {owner_id}: {e}")
        try:
            from app.services.supabase_client import get_supabase_client
            get_supabase_client().from_("messenger_pages").update({
                "last_message_at": datetime.now(timezone.utc).isoformat(),
                "last_error": None,
            }).eq("page_id", str(page_id)).execute()
        except Exception:
            pass

    return reply


def refresh_page_name(user_id: str, page_id: str) -> str:
    """Fill in a Page's real name once Facebook will tell us it.

    Reading a Page's own name needs `pages_read_engagement`, which a token
    generated without it does not have — so setup deliberately falls back to
    the page id rather than failing over something cosmetic. The cost only
    became visible later: the id ends up printed in the Connectors card AND in
    front of every assistant line in a saved transcript.

    Rather than making the owner reconnect, this retries whenever they open
    Connectors and heals the moment the permission appears. The one-hour
    cooldown is what stops a token that will never have the permission from
    buying a Graph round trip on every page load.

    Returns the new name, or "" when nothing changed.
    """
    if not page_id:
        return ""
    cooldown = f"msgr:namechk:{page_id}"
    try:
        client = _redis()
        if client.get(cooldown):
            return ""
        client.setex(cooldown, 3600, "1")
    except Exception:
        pass                      # Redis down is no reason to skip the lookup

    token = page_access_token(user_id, page_id)
    if not token:
        return ""
    try:
        with httpx.Client(timeout=8) as c:
            r = c.get(f"{GRAPH}/{settings.FACEBOOK_GRAPH_VERSION}/{page_id}",
                      params={"fields": "name"}, headers=_auth(token))
        if r.status_code != 200:
            logger.info(f"[Messenger] page name still unavailable: {r.text[:120]}")
            return ""
        name = ((r.json() or {}).get("name") or "").strip()
    except Exception as e:
        logger.info(f"[Messenger] page name lookup failed: {e}")
        return ""

    if not name or name == str(page_id):
        return ""
    try:
        from app.services.supabase_client import get_supabase_client
        (get_supabase_client().from_("messenger_pages").update({"page_name": name})
         .eq("user_id", user_id).eq("page_id", page_id).execute())
        logger.info(f"[Messenger] page {page_id} is named {name!r}")
    except Exception as e:
        logger.warning(f"[Messenger] could not store page name: {e}")
        return ""
    return name


def _visitor_name(psid: str, token: str) -> str:
    """The visitor's real name, for labelling a saved transcript.

    Graph will name anyone who has messaged the Page, which is the only reason
    this is reachable at all — it is not a lookup of strangers. Called once per
    stored conversation, never per message.

    Returns "" on ANY failure. A transcript that says "Visitor" is a small loss;
    a sweep that dies because Graph was slow would lose the conversation.
    """
    if not (psid and token):
        return ""
    try:
        with httpx.Client(timeout=8) as client:
            r = client.get(f"{GRAPH}/{settings.FACEBOOK_GRAPH_VERSION}/{psid}",
                           params={"fields": "first_name,last_name"},
                           headers=_auth(token))
        if r.status_code != 200:
            return ""
        data = r.json() or {}
        name = " ".join(p for p in (data.get("first_name"), data.get("last_name")) if p)
        return name.strip()
    except Exception as e:
        logger.info(f"[Messenger] visitor name unavailable: {e}")
        return ""


def _assistant_label(page: Dict[str, Any]) -> str:
    """What to call the assistant in a saved transcript.

    The Page's own name is what the visitor believes they are talking to, so it
    reads better than anything internal. Two things it is deliberately NOT:

      the assistant profile name  an owner's private label for a configuration
                                  ("Example — Support agent"), which would put
                                  a sample name in front of every reply
      a bare page id              page_name falls back to the numeric id when
                                  Meta gave us nothing, and "841132002427548:"
                                  is worse than no name at all
    """
    name = str(page.get("page_name") or "").strip()
    if name and not name.isdigit():
        return name
    return "Assistant"


def store_conversation(page: Dict[str, Any], psid: str, from_index: int = 0) -> bool:
    """Write a Messenger thread into the owner's Transcripts — opt-in only.

    Shaped like a voice_ai transcript (role/start/end/text) so it lands in the
    existing Transcripts view with no new UI, exactly as the widget does.

    Called when a thread goes quiet rather than after every message: a
    conversation is the unit an owner wants to read, and writing per-turn would
    produce a page of one-line transcripts nobody can use.
    """
    if not page.get("store_conversations"):
        return False
    history = _load_history(page["page_id"], psid)[from_index:]
    if not history:
        return False
    try:
        # Who said it, resolved ONCE and written into the transcript itself
        # rather than looked up when someone opens it. A stored conversation has
        # to stay readable after the Page is renamed, the assistant profile is
        # edited, or the Page is disconnected entirely.
        assistant_label = _assistant_label(page)
        visitor_label = _visitor_name(
            psid, page_access_token(page["user_id"], page["page_id"])) or "Visitor"

        turns = [{"role": t.get("role", "user"), "start": 0.0, "end": 0.0,
                  "text": t.get("text", ""),
                  "speaker": assistant_label if t.get("role") == "assistant"
                  else visitor_label}
                 for t in history]
        va.save_voice_ai_transcript(
            user_id=page["user_id"],
            session_id=f"messenger-{page['page_id']}-{psid[:12]}",
            turns=turns,
            duration_seconds=0.0,
            credits_used=float(settings.MESSENGER_CREDITS_PER_CONVERSATION),
            # Its own source_type: a Facebook visitor and a website visitor are
            # different audiences, and merging them makes "how is my Page
            # doing?" impossible to answer at a glance.
            source_type="messenger",
            title_prefix="Facebook message",
        )
        logger.info(f"[Messenger] stored transcript for page {page['page_id']}")
        return True
    except Exception as e:
        logger.error(f"[Messenger] transcript store failed: {e}")
        return False


def sweep_stale_threads() -> int:
    """Persist conversations that have gone quiet.

    A Messenger visitor never says goodbye — they simply stop replying — so
    idleness is the only reliable end-of-conversation signal, the same problem
    the widget solves with sweep_stale_widget_sessions.
    """
    stored = 0
    try:
        from app.services.supabase_client import get_supabase_client
        pages = (get_supabase_client().from_("messenger_pages")
                 .select("*").eq("store_conversations", True).execute().data) or []
        if not pages:
            return 0
        by_id = {str(p["page_id"]): p for p in pages}
        client = _redis()
        cutoff = time.time() - STALE_GRACE_SEC
        for key in client.scan_iter(match=f"{SESSION_PREFIX}*", count=500):
            name = key.decode() if isinstance(key, bytes) else key
            try:
                page_id, psid = name[len(SESSION_PREFIX):].split(":", 1)
            except ValueError:
                continue
            page = by_id.get(page_id)
            if not page:
                continue
            session = _load_session(page_id, psid)
            # How much of this thread is already in Transcripts. A flag was
            # wrong: hset merges, so once it was set the sweep skipped the
            # thread for good — a visitor who went quiet and came back within
            # the day had the whole second half of the conversation dropped,
            # while the Help page promised it was kept.
            stored_upto = int(session.get("stored_upto") or 0)
            if len(_load_history(page_id, psid)) <= stored_upto:
                continue
            if float(session.get("last_at") or 0) > cutoff:
                continue                      # still live — leave it alone
            turns_now = len(_load_history(page_id, psid))
            if store_conversation(page, psid, from_index=stored_upto):
                stored += 1
                # Each quiet spell produces one transcript covering what was
                # said since the last one. History is deliberately NOT cleared:
                # the visitor may come back inside the day and expect the
                # assistant to remember.
                _save_session(page_id, psid, {"stored_upto": str(turns_now)})
    except Exception as e:
        logger.warning(f"[Messenger] stale sweep failed: {e}")
    return stored


async def handle_payload(payload: Dict[str, Any]) -> int:
    """Process one webhook body. Returns how many messages were answered."""
    answered = 0
    for msg in extract_messages(payload):
        if msg['audio_url']:
            from app.services.user_service import get_user_profile
            from app.services.access_control import can_access,Service
            page=page_owner(msg['page_id'])
            if not page or not can_access(get_user_profile(page['user_id']),Service.MESSENGER):
                continue
        text = msg["text"]
        if not text and msg["audio_url"]:
            text = transcribe_voice_note(msg["audio_url"])
            if not text:
                # Say so rather than going quiet — silence on a voice note
                # looks like the Page is ignoring them.
                token = ""
                page = page_owner(msg["page_id"])
                if page:
                    token = page_access_token(page["user_id"], msg["page_id"])
                if token:
                    send_text(msg["page_id"], token, msg["psid"],
                              "Sorry, I couldn't make out that voice message. "
                              "Could you type it instead?")
                continue
        try:
            if await handle_message(msg["page_id"], msg["psid"], text, msg["mid"]):
                answered += 1
        except Exception as e:
            logger.error(f"[Messenger] turn failed for page {msg['page_id']}: {e}")
    return answered
