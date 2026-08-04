"""Cal.com booking backend.

Cal.com is worth a dedicated adapter because it already knows the things a raw
calendar does not: business hours, appointment length, buffers, lead time,
double-booking rules. `GET /v2/slots` returns slots that are genuinely
BOOKABLE, so we never have to reimplement scheduling — which is exactly the
trap of talking to Google Calendar directly, where free/busy will happily call
2 AM Sunday "available".

API VERSIONING. Cal.com's `cal-api-version` header has moved between releases
(2024-08-13 and 2024-09-04 are both in circulation for /slots depending on
when you read the docs). Both versions are therefore CONFIGURABLE per
connection, and the response parser accepts every shape we have seen rather
than pinning one — a rigid parser would break on their next bump, and it would
break inside a live conversation.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.config import settings

logger = logging.getLogger(__name__)

CALCOM_BASE = "https://api.cal.com/v2"
DEFAULT_SLOTS_VERSION = "2024-09-04"
DEFAULT_BOOKINGS_VERSION = "2024-08-13"

# How far either side of the requested time to look when suggesting
# alternatives. Wide enough to be useful, narrow enough to stay fast.
_ALTERNATIVE_WINDOW_HOURS = 8
_MAX_ALTERNATIVES = 4


def _headers(api_key: str, version: str) -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "cal-api-version": version,
        "Content-Type": "application/json",
    }


def _to_utc(value: str) -> Optional[datetime]:
    """Parse an ISO 8601 string to an aware UTC datetime.

    The assistant is instructed to send absolute ISO with an offset, but a
    naive string still turns up occasionally; treat it as UTC rather than
    throwing away the whole turn.
    """
    if not value:
        return None
    try:
        text = value.strip().replace("Z", "+00:00")
        moment = datetime.fromisoformat(text)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc)
    except Exception:
        return None


def _parse_slots(payload: Any) -> List[datetime]:
    """Pull bookable start times out of whatever /v2/slots returned.

    Seen in the wild: {data: {slots: {"2026-07-29": [{time}]}}},
    {data: {"2026-07-29": [{start}]}}, and a flat list. Accept all of them.
    """
    times: List[datetime] = []

    def _collect(entry):
        if isinstance(entry, str):
            moment = _to_utc(entry)
            if moment:
                times.append(moment)
        elif isinstance(entry, dict):
            for key in ("time", "start", "startTime"):
                if entry.get(key):
                    moment = _to_utc(entry[key])
                    if moment:
                        times.append(moment)
                    return

    def _walk(node):
        if isinstance(node, list):
            for item in node:
                _collect(item)
        elif isinstance(node, dict):
            for value in node.values():
                _walk(value)

    root = payload
    if isinstance(payload, dict):
        root = payload.get("data", payload)
        if isinstance(root, dict) and "slots" in root:
            root = root["slots"]
    _walk(root)
    return sorted(set(times))


def _fmt(moment: datetime, tz_name: str) -> str:
    """Render a UTC instant in the caller's timezone, for speaking aloud."""
    try:
        from zoneinfo import ZoneInfo
        local = moment.astimezone(ZoneInfo(tz_name or "UTC"))
    except Exception:
        local = moment
    return local.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")


def _get_slots(conn: Dict[str, Any], start: datetime, end: datetime) -> Optional[List[datetime]]:
    """Bookable slots in a window. None means the call itself failed."""
    import httpx

    secrets = conn.get("secrets") or {}
    config = conn.get("config") or {}
    api_key = secrets.get("api_key")
    event_type_id = config.get("event_type_id")
    if not api_key or not event_type_id:
        return None

    params = {
        "eventTypeId": str(event_type_id),
        "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    version = config.get("slots_api_version") or DEFAULT_SLOTS_VERSION
    try:
        with httpx.Client(timeout=settings.VOICE_TOOL_TIMEOUT_SEC) as client:
            response = client.get(
                f"{CALCOM_BASE}/slots", params=params, headers=_headers(api_key, version)
            )
        if response.status_code >= 400:
            logger.warning(f"[CalCom] slots HTTP {response.status_code}: {response.text[:200]}")
            return None
        return _parse_slots(response.json())
    except Exception as e:
        logger.warning(f"[CalCom] slots call failed: {e}")
        return None


_CONFLICT_MARKERS = (
    "already has booking",
    "is not available",
    "no_available_users_found_error",
    "slot not available",
    "already booked",
)


def _is_slot_conflict(body: str) -> bool:
    """Does this 4xx body mean 'that time is taken' rather than 'we are broken'?

    Cal.com reports a taken slot as a 400 with the reason in the message, so the
    status code alone cannot tell a recoverable conflict from a real failure —
    and the difference decides whether the assistant offers another time or
    apologises and takes a message.
    """
    low = (body or "").lower()
    return any(m in low for m in _CONFLICT_MARKERS)


def check_availability(arguments: Dict[str, Any], context, conn: Dict[str, Any]) -> str:
    """Is the requested slot bookable? Answer in prose, with alternatives."""
    tz_name = (arguments.get("timeZone") or context.timezone or "UTC").strip()
    requested = _to_utc(arguments.get("startDateTime", ""))
    if not requested:
        return (
            "COULD NOT READ THE TIME — ask the person to say the day and time "
            "again, then try once more."
        )

    window_start = requested - timedelta(hours=_ALTERNATIVE_WINDOW_HOURS)
    window_end = requested + timedelta(hours=_ALTERNATIVE_WINDOW_HOURS)
    slots = _get_slots(conn, window_start, window_end)

    if slots is None:
        return (
            "UNAVAILABLE — the booking system didn't respond. Tell the person you "
            "couldn't check right now and offer to take their details."
        )

    # Cal.com already applied business hours, buffers and existing bookings, so
    # "is my requested start in this set" is the entire availability question.
    if any(abs((slot - requested).total_seconds()) < 60 for slot in slots):
        return f"FREE — {_fmt(requested, tz_name)} is available."

    if not slots:
        return (
            f"BUSY — nothing is available around {_fmt(requested, tz_name)}. "
            "Ask the person for a different day."
        )

    nearest = sorted(slots, key=lambda s: abs((s - requested).total_seconds()))[:_MAX_ALTERNATIVES]
    offered = ", ".join(_fmt(s, tz_name) for s in sorted(nearest))
    # Alternatives are what turn a refusal into a booking — a bare "no" leaves
    # the assistant with nothing to say next.
    return f"BUSY — {_fmt(requested, tz_name)} isn't available. Nearest free: {offered}."


def book_appointment(arguments: Dict[str, Any], context, conn: Dict[str, Any]) -> str:
    """Create the booking."""
    import httpx

    secrets = conn.get("secrets") or {}
    config = conn.get("config") or {}
    api_key = secrets.get("api_key")
    event_type_id = config.get("event_type_id")
    if not api_key or not event_type_id:
        return "NOT CONNECTED — no booking system is connected. Offer to take their details instead."

    start = _to_utc(arguments.get("startDateTime", ""))
    name = (arguments.get("name") or "").strip()
    if not start:
        return "COULD NOT READ THE TIME — confirm the day and time with the person, then try again."
    if not name:
        return "NEED A NAME — ask the person for their name before booking."

    tz_name = (arguments.get("timeZone") or context.timezone or "UTC").strip()
    attendee = {
        "name": name,
        "email": (arguments.get("email") or "").strip() or "noreply@soundinked.com",
        "timeZone": tz_name,
    }
    phone = (arguments.get("phone") or "").strip()
    if phone:
        attendee["phoneNumber"] = phone

    body = {
        "eventTypeId": int(event_type_id),
        "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),   # Cal.com wants UTC
        "attendee": attendee,
    }
    notes = (arguments.get("notes") or arguments.get("service") or "").strip()
    if notes:
        body["bookingFieldsResponses"] = {"notes": notes}

    version = config.get("bookings_api_version") or DEFAULT_BOOKINGS_VERSION
    try:
        with httpx.Client(timeout=settings.VOICE_TOOL_TIMEOUT_SEC) as client:
            response = client.post(
                f"{CALCOM_BASE}/bookings", json=body, headers=_headers(api_key, version)
            )
    except Exception as e:
        logger.warning(f"[CalCom] booking call failed: {e}")
        return (
            "UNAVAILABLE — the booking system didn't respond, so nothing was booked. "
            "Tell the person and offer to take their details."
        )

    if response.status_code >= 400:
        detail = response.text[:200]
        logger.warning(f"[CalCom] booking HTTP {response.status_code}: {detail}")
        # 4xx usually means the slot went in the meantime, or a required field
        # is missing on the event type. Say so plainly rather than claiming a
        # booking that does not exist.
        #
        # Cal.com signals "slot taken" with a 400, NOT a 409 — verified against
        # the live API 2026-08-04:
        #   400 {"error":{"message":"User either already has booking at this
        #        time or is not available"}}
        # so matching on the status alone sent a perfectly recoverable conflict
        # down the generic path, and the assistant offered to "take their
        # details so someone can confirm" instead of simply proposing another
        # time. This matters because /v2/slots lags a fresh booking by up to a
        # minute, so the caller was told the slot was free seconds earlier —
        # the conflict is the EXPECTED outcome of that race, not an outage.
        if response.status_code == 409 or _is_slot_conflict(detail):
            return ("JUST TAKEN — someone booked that slot moments ago. Apologise and "
                    "offer to check another time.")
        return ("COULD NOT BOOK — the booking system rejected it, so nothing was booked. "
                "Apologise and offer to take their details so someone can confirm.")

    return (
        f"BOOKED — confirmed for {_fmt(start, tz_name)} under {name}. "
        "Tell them it's confirmed and that they'll get an email."
    )


def verify_credentials(api_key: str) -> tuple[bool, str]:
    """Check an API key before storing it, so a typo fails at setup rather than
    silently inside someone's first real conversation."""
    import httpx
    try:
        with httpx.Client(timeout=10) as client:
            response = client.get(
                f"{CALCOM_BASE}/me", headers=_headers(api_key, DEFAULT_BOOKINGS_VERSION)
            )
        if response.status_code == 200:
            data = response.json()
            payload = data.get("data", data) if isinstance(data, dict) else {}
            label = payload.get("email") or payload.get("username") or "Cal.com"
            return True, label
        if response.status_code in (401, 403):
            return False, "That API key was rejected by Cal.com."
        return False, f"Cal.com returned HTTP {response.status_code}."
    except Exception as e:
        return False, f"Could not reach Cal.com: {e}"
