"""The booking tools, and the choice of who fulfils them.

ONE pair of tools — check_availability and book_appointment — no matter how the
customer's calendar is reached. The alternative (each provider registering its
own) collides on tool name the moment someone connects two, and would show the
model two ways to do the same thing, which is a reliable way to make it pick
badly.

Provider precedence when more than one is connected:

    Cal.com  >  webhook

Cal.com knows about business hours, buffers and durations, so its answers are
structurally better. A webhook is the escape hatch: it can reach anything, but
all of that logic lives in the customer's workflow.
"""
import logging
from typing import Any, Dict, Optional

from app.services.voice_tools.base import ToolContext, ToolSpec
from app.services.voice_tools.registry import register

logger = logging.getLogger(__name__)

_ISO_HINT = "ISO 8601 with timezone, e.g. 2026-07-29T14:00:00+08:00"

# Order matters: first connected provider wins.
_PROVIDER_ORDER = ("calcom", "webhook")

_NOT_CONNECTED = (
    "NOT CONNECTED — no booking system is connected. Tell the person you can't "
    "check or book directly, and offer to take their name and contact details "
    "so someone can confirm."
)


def _active_provider(user_id: str):
    """(provider_name, connection) for the first connected backend, or None."""
    from app.services.connection_service import get_connection
    for provider in _PROVIDER_ORDER:
        conn = get_connection(user_id, provider)
        if conn:
            return provider, conn
    return None


def booking_available(user_id: str) -> bool:
    """Whether either backend is connected — drives whether these tools are
    OFFERED at all. Promising a lookup we cannot perform is worse than never
    mentioning it."""
    from app.services.connection_service import has_connection
    return any(has_connection(user_id, p) for p in _PROVIDER_ORDER)


def _dispatch(tool: str, arguments: Dict[str, Any], context: ToolContext) -> str:
    active = _active_provider(context.user_id)
    if not active:
        return _NOT_CONNECTED
    provider, conn = active

    if provider == "calcom":
        from app.services.voice_tools.providers import calcom
        handlers = {
            "check_availability": calcom.check_availability,
            "book_appointment": calcom.book_appointment,
            "find_booking": calcom.find_booking,
            "reschedule_appointment": calcom.reschedule_appointment,
            "cancel_appointment": calcom.cancel_appointment,
        }
        handler = handlers.get(tool)
        if handler is None:
            return (f"UNAVAILABLE — {tool.replace('_', ' ')} isn't supported. Tell the "
                    "person you can't do that part yourself and offer to pass it on.")
        return handler(arguments, context, conn)

    # webhook: the owner also chooses which tools their workflow answers.
    allowed = (conn.get("config") or {}).get("tools") or []
    if tool not in allowed:
        return (
            f"UNAVAILABLE — {tool.replace('_', ' ')} isn't enabled. Tell the person "
            "you can't do that part yourself and offer to pass it on."
        )
    from app.services.voice_tools.providers.webhook import post_to_webhook
    return post_to_webhook(tool, arguments, context, conn)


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
    handler=lambda args, ctx: _dispatch("check_availability", args, ctx),
    speak_while_running="Let me check the calendar.",
)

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
            "notes": {"type": "string", "description": (
                "Anything else worth passing on. Ask once if they haven't "
                "mentioned anything; if they say there's nothing, send this "
                "empty and book anyway — never keep asking."
            )},
        },
        "required": ["startDateTime", "name"],
    },
    handler=lambda args, ctx: _dispatch("book_appointment", args, ctx),
    speak_while_running="Booking that in for you now.",
)

_FIND_BOOKING = ToolSpec(
    name="find_booking",
    description=(
        "Find someone's existing appointment before changing anything. Ask which "
        "email address or phone number they booked with and pass it here. ALWAYS "
        "call this first — you cannot move or cancel an appointment you have not "
        "looked up, and never guess a booking reference. After it returns, read "
        "the date and time back to the person and get an explicit yes before "
        "calling reschedule_appointment or cancel_appointment."
    ),
    parameters={
        "type": "object",
        "properties": {
            "email": {"type": "string", "description": "The email they booked with, if that's what they have."},
            "phone": {"type": "string", "description": "The phone number they booked with, if they used a phone instead."},
            "timeZone": {"type": "string", "description": "IANA timezone, e.g. Asia/Manila."},
        },
    },
    handler=lambda args, ctx: _dispatch("find_booking", args, ctx),
    speak_while_running="Let me look that up.",
)

_RESCHEDULE_APPOINTMENT = ToolSpec(
    name="reschedule_appointment",
    description=(
        "Move an existing appointment to a new time. Call this as soon as "
        "find_booking has returned the appointment, you have read the current "
        "date and time back, and the person has confirmed it is the right one "
        "and said when to move it to. Pass the booking reference exactly as "
        "find_booking gave it. You do NOT need to check availability first — "
        "if the new time is taken this says so and leaves the original "
        "appointment untouched, so go ahead and call it."
    ),
    parameters={
        "type": "object",
        "properties": {
            "bookingUid": {"type": "string", "description": "The reference from find_booking."},
            "newStartDateTime": {"type": "string", "description": f"The confirmed new start. {_ISO_HINT}"},
            "timeZone": {"type": "string", "description": "IANA timezone, e.g. Asia/Manila."},
            "reason": {"type": "string", "description": "Why they're moving it, if they said."},
        },
        "required": ["bookingUid", "newStartDateTime"],
    },
    handler=lambda args, ctx: _dispatch("reschedule_appointment", args, ctx),
    speak_while_running="Moving that for you now.",
)

_CANCEL_APPOINTMENT = ToolSpec(
    name="cancel_appointment",
    description=(
        "Cancel an existing appointment. Only call this AFTER find_booking "
        "returned it, you read the date and time back, and the person "
        "explicitly confirmed they want THAT appointment cancelled. Cancelling "
        "cannot be undone, so never call it on an assumption."
    ),
    parameters={
        "type": "object",
        "properties": {
            "bookingUid": {"type": "string", "description": "The reference from find_booking."},
            "reason": {"type": "string", "description": "Why they're cancelling, if they said."},
        },
        "required": ["bookingUid"],
    },
    handler=lambda args, ctx: _dispatch("cancel_appointment", args, ctx),
    speak_while_running="Cancelling that now.",
)

# Availability is per-ACCOUNT, not per-provider — see registry._is_available.
_CHECK_AVAILABILITY._requires_booking = True
_BOOK_APPOINTMENT._requires_booking = True
_FIND_BOOKING._requires_booking = True
_RESCHEDULE_APPOINTMENT._requires_booking = True
_CANCEL_APPOINTMENT._requires_booking = True


def register_booking_tools() -> None:
    """Idempotent; called every turn alongside the built-ins."""
    register(_CHECK_AVAILABILITY)
    register(_BOOK_APPOINTMENT)
    register(_FIND_BOOKING)
    register(_RESCHEDULE_APPOINTMENT)
    register(_CANCEL_APPOINTMENT)
