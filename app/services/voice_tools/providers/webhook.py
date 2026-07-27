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
from app.services.voice_tools.base import ToolContext

logger = logging.getLogger(__name__)


def post_to_webhook(tool: str, arguments: Dict[str, Any], context: ToolContext,
                    conn: Dict[str, Any]) -> str:
    """Call the owner's webhook and turn whatever comes back into prose.

    The connection is passed in: booking.py already resolved which provider is
    active, and looking it up again here would cost a second round trip inside
    a turn someone is waiting on.
    """
    import httpx
    from app.services.connection_service import mark_used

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
