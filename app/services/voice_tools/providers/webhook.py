"""Bring-your-own-webhook tools.

The customer points us at an endpoint they control — n8n, Make, Zapier, or their
own server — and their workflow answers the assistant's tool calls. No OAuth, no
vendor account, and it works with whatever calendar or CRM they have already
automated. This is the same shape Vapi's custom tools use, which is why it drops
straight into an existing n8n setup.

WIRE FORMAT
-----------
We POST (Content-Type: application/json):

    {
      "event": "tool.call",
      "timestamp": 1716000000,
      "tool": "check_availability",
      "arguments": { ... },                     // matches the tool's schema
      "conversation": { "channel": "chat", "surface": "widget",
                        "timezone": "Asia/Manila" }
    }

Signed with HMAC-SHA256 over the exact body when a signing secret is set:

    X-SoundInked-Signature: sha256=<hex>

We accept back, in order of preference:

    {"result": "FREE — Wed 2 PM is open."}      // preferred
    {"message": "..."}                          // common n8n habit
    "plain text"                                // also fine
    anything else JSON                          // stringified as a last resort

The response is deliberately forgiving. n8n users routinely return whatever
their last node produced, and a workflow that "worked" but returned the wrong
envelope would be a miserable thing to debug from inside a voice call.

WHAT TO RETURN
--------------
Prose the assistant can say, not data for a program. "BUSY — 2 PM is taken.
Nearest free: 3 PM, 4:30 PM" produces a far better reply than
{"available": false}, because the string IS what the model reasons from.
"""
import hashlib
import hmac
import json
import logging
import time
from typing import Any, Dict

from app.config import settings
from app.services.voice_tools.base import ToolContext, ToolSpec
from app.services.voice_tools.registry import register

logger = logging.getLogger(__name__)

_ISO_HINT = "ISO 8601 with timezone, e.g. 2026-07-29T14:00:00+08:00"


def _post_to_webhook(tool: str, arguments: Dict[str, Any], context: ToolContext) -> str:
    """Call the owner's webhook and turn whatever comes back into prose."""
    import httpx
    from app.services.connection_service import get_connection, mark_used

    conn = get_connection(context.user_id, "webhook")
    if not conn:
        return (
            "NOT CONNECTED — no booking system is connected. Tell the person you "
            "can't check or book directly, and offer to take their name and "
            "contact details so someone can confirm."
        )

    allowed = (conn.get("config") or {}).get("tools") or []
    if tool not in allowed:
        return (
            f"UNAVAILABLE — {tool} is not enabled. Tell the person you can't do "
            "that part yourself and offer to pass it on."
        )

    secrets = conn.get("secrets") or {}
    url = secrets.get("url")
    if not url:
        return "NOT CONNECTED — no booking system is connected. Offer to take their details instead."

    body = {
        "event": "tool.call",
        "timestamp": int(time.time()),
        "tool": tool,
        "arguments": arguments,
        "conversation": {
            "channel": context.channel,
            "surface": context.surface,
            "timezone": context.timezone,
        },
    }
    payload = json.dumps(body, ensure_ascii=False).encode()

    headers = {"Content-Type": "application/json", "User-Agent": "SoundInked-Assistant/1"}
    signing_secret = secrets.get("signing_secret") or ""
    if signing_secret:
        headers["X-SoundInked-Signature"] = "sha256=" + hmac.new(
            signing_secret.encode(), payload, hashlib.sha256
        ).hexdigest()

    try:
        # Short and un-retried on purpose. A slow workflow must become a spoken
        # "I couldn't check just now", never a turn that hangs — the person is
        # waiting in real time and cannot interrupt.
        with httpx.Client(timeout=settings.VOICE_TOOL_TIMEOUT_SEC) as client:
            response = client.post(url, content=payload, headers=headers)
    except Exception as e:
        logger.warning(f"[WebhookTool] {tool} could not reach {url}: {e}")
        mark_used(context.user_id, "webhook", f"unreachable: {e}")
        return (
            "UNAVAILABLE — the booking system didn't respond. Tell the person you "
            "couldn't check right now and offer to take their details."
        )

    if response.status_code >= 400:
        logger.warning(f"[WebhookTool] {tool} got HTTP {response.status_code}")
        mark_used(context.user_id, "webhook", f"HTTP {response.status_code}")
        return (
            "UNAVAILABLE — the booking system returned an error. Tell the person "
            "you couldn't check right now and offer to take their details."
        )

    mark_used(context.user_id, "webhook")
    return _extract_result(response)


def _extract_result(response) -> str:
    """Pull a speakable string out of whatever the workflow returned."""
    text = (response.text or "").strip()
    if not text:
        return "No answer came back from the booking system. Say you couldn't check just now."

    try:
        data = response.json()
    except Exception:
        return text[:1500]          # plain text body — perfectly fine

    if isinstance(data, dict):
        for key in ("result", "message", "text", "output", "answer"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:1500]
    elif isinstance(data, list) and data:
        # n8n hands back an array of items by default.
        first = data[0]
        if isinstance(first, str) and first.strip():
            return first.strip()[:1500]
        if isinstance(first, dict):
            for key in ("result", "message", "text", "output", "answer"):
                value = first.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()[:1500]

    # Nothing recognisable — hand the model the JSON rather than an error. It
    # can usually still answer from it, and that beats a dead end.
    return json.dumps(data, ensure_ascii=False)[:1500]


# ── Tool specs ────────────────────────────────────────────────────────────
# The descriptions ARE the routing logic — they are the only thing deciding
# when the model reaches for these. Written as instructions, including when
# NOT to call.

_CHECK_AVAILABILITY = ToolSpec(
    name="check_availability",
    description=(
        "Check whether a specific appointment slot is free. ALWAYS call this "
        "before telling anyone a time is available and before booking anything "
        "— never guess, and never rely on what you were told earlier in the "
        "conversation. Work out the absolute date from today's date before "
        "calling; do not pass phrases like 'tomorrow'."
    ),
    parameters={
        "type": "object",
        "properties": {
            "startDateTime": {"type": "string", "description": f"When the appointment would start. {_ISO_HINT}"},
            "durationMinutes": {"type": "integer", "description": "How long it should last. Omit for the default."},
            "timeZone": {"type": "string", "description": "IANA timezone, e.g. Asia/Manila."},
            "service": {"type": "string", "description": "What the appointment is for, if the person said."},
        },
        "required": ["startDateTime"],
    },
    handler=lambda args, ctx: _post_to_webhook("check_availability", args, ctx),
    speak_while_running="Let me check the calendar.",
)
_CHECK_AVAILABILITY._requires_connection = "webhook"

_BOOK_APPOINTMENT = ToolSpec(
    name="book_appointment",
    description=(
        "Book the appointment. Only call this AFTER check_availability said the "
        "exact slot is free AND the person has explicitly confirmed the day, the "
        "time and their name. Never book speculatively, never book a slot you "
        "have not just checked, and never call it twice for the same request."
    ),
    parameters={
        "type": "object",
        "properties": {
            "startDateTime": {"type": "string", "description": f"Confirmed start. {_ISO_HINT}"},
            "durationMinutes": {"type": "integer", "description": "Length in minutes. Omit for the default."},
            "timeZone": {"type": "string", "description": "IANA timezone, e.g. Asia/Manila."},
            "name": {"type": "string", "description": "The person's name, as they gave it."},
            "email": {"type": "string", "description": "Their email, if given."},
            "phone": {"type": "string", "description": "Their phone number, if given."},
            "service": {"type": "string", "description": "What the appointment is for."},
            "notes": {"type": "string", "description": "Anything else worth passing on."},
        },
        "required": ["startDateTime", "name"],
    },
    handler=lambda args, ctx: _post_to_webhook("book_appointment", args, ctx),
    speak_while_running="Booking that in for you now.",
)
_BOOK_APPOINTMENT._requires_connection = "webhook"


def register_webhook_tools() -> None:
    """Idempotent; called every turn alongside the built-ins."""
    register(_CHECK_AVAILABILITY)
    register(_BOOK_APPOINTMENT)
