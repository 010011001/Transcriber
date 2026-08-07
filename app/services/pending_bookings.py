"""Bookings taken while the calendar provider was unreachable.

Cal.com goes slow or down, and the conversation used to end there — "I
couldn't check the schedule", and the caller walks. This holds the booking,
tells them plainly that the confirmation is following, and delivers it when the
provider comes back.

THE PROMISE IS THE HARD PART, not the queue. Telling someone they are booked
and then failing to deliver is worse than telling them to call back, so:

  * a booking is only held when we have POSITIVE evidence the slot was free —
    a cached availability read. Blind promises are refused.
  * a held slot counts as TAKEN for everyone else, enforced by a unique index
    rather than by a check two requests can both pass.
  * if it cannot be delivered, a human is told, with the caller's details. It
    is never silently dropped.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# How many delivery attempts before it stops trying and asks for a human.
# Flushed once a minute, so this is roughly ten minutes of outage tolerated
# before the owner is asked to phone someone.
MAX_ATTEMPTS = 10

TABLE = "pending_bookings"


def _client():
    from app.services.supabase_client import get_supabase_client
    return get_supabase_client()


def hold(user_id: str, event_type_id: int, start_at: datetime,
         name: str, email: str = "", phone: str = "", notes: str = "",
         timezone_name: str = "UTC", duration_min: Optional[int] = None,
         service: str = "") -> Optional[Dict[str, Any]]:
    """Hold a slot until the provider is reachable.

    Returns the stored row, or None if the slot is already held — which is the
    double-booking guard doing its job, and the caller must be told the time
    has gone.
    """
    row = {
        "user_id": user_id,
        "event_type_id": int(event_type_id),
        "start_at": start_at.astimezone(timezone.utc).isoformat(),
        "duration_min": duration_min,
        "attendee_name": name,
        "attendee_email": email or None,
        "attendee_phone": phone or None,
        "notes": notes or None,
        # Its own column, not folded into notes: the owner can REQUIRE
        # this, and delivery replays through the same requirements gate.
        "service": service or None,
        "timezone": timezone_name or "UTC",
    }
    try:
        res = _client().from_(TABLE).insert(row).execute()
        data = getattr(res, "data", None) or []
        return data[0] if data else row
    except Exception as e:
        # A unique-index violation here is the CORRECT outcome for a slot
        # someone else is already holding, not an error to retry.
        if _is_duplicate(e):
            logger.info("[Pending] slot already held: event_type=%s start=%s",
                        event_type_id, start_at)
            return None
        logger.error("[Pending] could not hold a booking: %s", e)
        raise


def _is_duplicate(err: Exception) -> bool:
    text = str(err).lower()
    return "duplicate" in text or "23505" in text or "unique" in text


def held_slots(event_type_id: int, start: datetime, end: datetime) -> List[datetime]:
    """Start times held for this event type in a window.

    Availability subtracts these, so a slot someone is waiting on is not
    offered to the next caller — the whole reason the queue can be trusted.
    """
    try:
        res = (_client().from_(TABLE)
               .select("start_at")
               .eq("event_type_id", int(event_type_id))
               .eq("status", "pending")
               .gte("start_at", start.astimezone(timezone.utc).isoformat())
               .lte("start_at", end.astimezone(timezone.utc).isoformat())
               .execute())
    except Exception as e:
        # Never let this break a booking flow: failing OPEN here can only cost
        # a double-booking Cal.com itself would then refuse, whereas failing
        # closed would hide real availability.
        logger.warning("[Pending] could not read held slots: %s", e)
        return []

    out = []
    for r in getattr(res, "data", None) or []:
        try:
            out.append(datetime.fromisoformat(
                str(r["start_at"]).replace("Z", "+00:00")).astimezone(timezone.utc))
        except Exception:
            continue
    return out


def due(limit: int = 25) -> List[Dict[str, Any]]:
    """Pending bookings to try, oldest first."""
    try:
        res = (_client().from_(TABLE).select("*")
               .eq("status", "pending")
               .order("created_at", desc=False)
               .limit(limit).execute())
        return getattr(res, "data", None) or []
    except Exception as e:
        logger.warning("[Pending] could not list due bookings: %s", e)
        return []


def delivered(row_id: str) -> None:
    """It reached Cal.com. The queue's job is done, so drop it."""
    try:
        _client().from_(TABLE).delete().eq("id", row_id).execute()
    except Exception as e:
        logger.warning("[Pending] could not clear delivered booking %s: %s", row_id, e)


def note_failure(row_id: str, attempts: int, error: str) -> None:
    """Record an attempt. At MAX_ATTEMPTS it stops trying and asks for a human.

    Marked `failed` rather than deleted: the caller's details are the only way
    anyone can put this right, and throwing them away to keep a table tidy
    would be the worst possible tidy-up.
    """
    patch = {
        "attempts": attempts + 1,
        "last_error": (error or "")[:400],
        "last_attempt_at": datetime.now(timezone.utc).isoformat(),
    }
    if attempts + 1 >= MAX_ATTEMPTS:
        patch["status"] = "failed"
    try:
        _client().from_(TABLE).update(patch).eq("id", row_id).execute()
    except Exception as e:
        logger.warning("[Pending] could not record failure for %s: %s", row_id, e)


def needing_a_human(older_than_minutes: int = 0) -> List[Dict[str, Any]]:
    """Bookings that gave up, for Hermes to raise with the owner."""
    try:
        cutoff = (datetime.now(timezone.utc)
                  - timedelta(minutes=older_than_minutes)).isoformat()
        res = (_client().from_(TABLE).select("*")
               .eq("status", "failed")
               .lte("created_at", cutoff)
               .limit(25).execute())
        return getattr(res, "data", None) or []
    except Exception as e:
        logger.warning("[Pending] could not list failed bookings: %s", e)
        return []
