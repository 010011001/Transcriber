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
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.config import settings

logger = logging.getLogger(__name__)

CALCOM_BASE = "https://api.cal.com/v2"
DEFAULT_SLOTS_VERSION = "2024-09-04"
DEFAULT_BOOKINGS_VERSION = "2024-08-13"
# /v2/event-types answers on the older header; the bookings version is tried as
# a fallback because Cal.com has moved this one too.
DEFAULT_EVENT_TYPES_VERSION = "2024-06-14"

# Listing event types happens at SETUP, not inside a conversation, so it can
# afford to wait a little longer than an availability check.
SETUP_TIMEOUT_SEC = 15.0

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


def _get_with_one_retry(url: str, params: Dict[str, str], headers: Dict[str, str],
                        timeout: float):
    """GET, retrying ONCE if the read times out.

    Measured against the live API 2026-08-06: /v2/bookings answers in ~0.4s
    median, and one call in four blew past the 6s budget entirely. That tail is
    why a caller asking to move an appointment was told "I couldn't retrieve
    your booking right now" for something that works most of the time.

    Only a TIMEOUT is retried. An HTTP error is an answer — repeating it just
    doubles the wait before saying the same thing. Reads are safe to repeat;
    this must never be used for a write, where a retry could double-book.
    """
    import httpx

    for attempt in (1, 2):
        try:
            with httpx.Client(timeout=timeout) as client:
                return client.get(url, params=params, headers=headers)
        except Exception as e:
            transient = isinstance(e, (httpx.TimeoutException, httpx.TransportError))
            if attempt == 2 or not transient:
                raise
            logger.warning(f"[CalCom] {url.rsplit('/', 1)[-1]} timed out — retrying once")
            _note_timeout()
    return None


_TIMEOUT_COUNTER_KEY = "calcom:timeouts"


def _note_timeout() -> None:
    """Count provider timeouts in a rolling hour, for Hermes to read.

    Without this the only signal that Cal.com is degrading is a customer
    saying booking stopped working — which is how 2026-08-07 was found. The
    counter is deliberately cheap and lossy: it exists to raise a hand, not to
    be a metrics system.
    """
    try:
        from app.services.redis_service import get_redis_client
        r = get_redis_client()
        bucket = f"{_TIMEOUT_COUNTER_KEY}:{int(time.time() // 3600)}"
        r.incr(bucket)
        r.expire(bucket, 7200)
    except Exception:
        pass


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


def _caller_time(value: str, tz_name: str) -> Optional[datetime]:
    """A time the MODEL produced, read as wall-clock in the BUSINESS's timezone.

    The offset the model attaches is not trustworthy. In one observed booking
    conversation it claimed America/Chicago, then America/New_York, then UTC —
    three different absolute instants for the same spoken "10am" — and then
    formatted its reply in the invented zone, so it reported "10:00 AM is
    available" having actually checked 15:00. A booking would have landed five
    hours from what the caller asked for, with a confirmation that looked right.

    So the wall-clock is kept and the zone is replaced with the owner's. When a
    visitor says "10am" to a local business they mean 10am at that business;
    that reading is right far more often than whatever the model guessed. Note
    this is only for times the model authored — times that come BACK from
    Cal.com are authoritative and go through _to_utc untouched.
    """
    moment = _to_utc(value)
    if moment is None:
        return None
    try:
        naive = datetime.fromisoformat((value or "").strip().replace("Z", "+00:00"))
    except Exception:
        return moment
    try:
        from zoneinfo import ZoneInfo
        return naive.replace(tzinfo=ZoneInfo(tz_name or "UTC")).astimezone(timezone.utc)
    except Exception:
        return moment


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


def _slots_cache_key(event_type_id: Any, start: datetime, end: datetime) -> str:
    return "calcom:slots:%s:%s:%s" % (
        event_type_id,
        start.strftime("%Y%m%dT%H%M"),
        end.strftime("%Y%m%dT%H%M"),
    )


def _read_slots_cache(key: str):
    """(slots, age_seconds) or (None, None). Never raises."""
    try:
        import json
        from app.services.redis_service import get_redis_client
        raw = get_redis_client().get(key)
        if not raw:
            return None, None
        if isinstance(raw, bytes):
            raw = raw.decode()
        payload = json.loads(raw)
        slots = [_to_utc(t) for t in payload.get("slots") or []]
        return [s for s in slots if s], time.time() - float(payload.get("ts") or 0)
    except Exception:
        return None, None


def _write_slots_cache(key: str, slots: List[datetime]) -> None:
    try:
        import json
        from app.services.redis_service import get_redis_client
        get_redis_client().set(
            key,
            json.dumps({"ts": time.time(),
                        "slots": [s.strftime("%Y-%m-%dT%H:%M:%SZ") for s in slots]}),
            ex=settings.CALCOM_SLOTS_STALE_SEC,
        )
    except Exception:
        pass          # a cache that cannot be written must not break a booking


def _get_slots(conn: Dict[str, Any], start: datetime, end: datetime) -> Optional[List[datetime]]:
    """Bookable slots in a window. None means we could not find out at all.

    Answers are cached briefly, and the last answer is served if Cal.com then
    fails. That is safe, and it is the point: book_appointment is the authority
    and already reports a taken slot honestly, so a slightly old availability
    read costs at most one extra exchange — while asking live every single time
    means one slow provider moment ends the booking, which is what happened on
    2026-08-07. Reads may be stale; writes never are.
    """
    secrets = conn.get("secrets") or {}
    config = conn.get("config") or {}
    api_key = secrets.get("api_key")
    event_type_id = config.get("event_type_id")
    if not api_key or not event_type_id:
        return None

    key = _slots_cache_key(event_type_id, start, end)
    cached, age = _read_slots_cache(key)
    if cached is not None and age is not None and age < settings.CALCOM_SLOTS_FRESH_SEC:
        return cached

    params = {
        "eventTypeId": str(event_type_id),
        "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    version = config.get("slots_api_version") or DEFAULT_SLOTS_VERSION
    try:
        response = _get_with_one_retry(
            f"{CALCOM_BASE}/slots", params, _headers(api_key, version),
            settings.CALCOM_READ_TIMEOUT_SEC)
        if response.status_code >= 400:
            logger.warning(f"[CalCom] slots HTTP {response.status_code}: {response.text[:200]}")
            return None
        slots = _parse_slots(response.json())
        _write_slots_cache(key, slots)
        return slots
    except Exception as e:
        if cached is not None and age is not None and age < settings.CALCOM_SLOTS_STALE_SEC:
            logger.warning(
                "[CalCom] slots call failed (%s) — serving the answer from %ds ago "
                "rather than telling the caller we cannot check", e, int(age))
            return cached
        logger.warning(f"[CalCom] slots call failed: {e}")
        return None


# ── What an owner may insist on before a booking is taken ────────────────
#
# One rule is NOT configurable: every booking must carry an email or a phone
# number. Without one the booking cannot be found again, so it can never be
# moved or cancelled — and until 2026-08-05 a missing email was silently
# replaced with noreply@soundinked.com, which produced bookings the caller
# never got a confirmation for and nobody could ever look up.
#
# Everything else is the owner's call, stored on the connection config.
#
# `require_notes` is deliberately NOT in this list. "Anything else to pass on?"
# has "nothing" as a legitimate answer, so blocking on an empty value made
# booking impossible for anyone with nothing to add: the caller said "no extra
# notes", the model faithfully sent notes="", the server said NEED MORE DETAIL,
# and the model asked again — observed looping three times without ever
# booking. It now prompts once (see the `notes` tool parameter) and books
# either way.
BOOKING_REQUIREMENT_KEYS = ("require_email", "require_phone", "require_service")

# Used when a caller gives a phone but no email. Cal.com demands an email on the
# attendee, so this is unavoidable — but the phone is also written into the
# booking's notes, and phone lookup matches on the attendee record rather than
# this address, so the booking stays findable.
NO_EMAIL_PLACEHOLDER = "noreply@soundinked.com"

# Reads may fail fast — a slow availability check just costs the caller a beat.
# WRITES may not. VOICE_TOOL_TIMEOUT_SEC is 6s, and a Cal.com booking POST has
# been measured taking longer than that: the client gave up, we told the caller
# "nothing was booked", and Cal.com had created the appointment anyway
# (observed 2026-08-05 on a live test). That GHOST BOOKING is the worst outcome
# available — the caller rebooks or walks, and the owner has a phantom slot.
# So writes get a longer budget, and a timeout is VERIFIED rather than assumed
# to mean failure.
WRITE_TIMEOUT_SEC = 20.0


def _find_booking_at(conn: Dict[str, Any], start: datetime,
                     email: str = "", phone: str = "") -> Optional[Dict[str, Any]]:
    """Did a booking for this person at this time actually land?

    Used only after a write times out, where the honest answer is "we do not
    know" — and asking is much better than guessing.
    """
    params = {"attendeeEmail": email} if email else {
        "eventTypeId": str((conn.get("config") or {}).get("event_type_id"))}
    rows = _upcoming(conn, params) or []
    for booking in rows:
        when = _to_utc(str(booking.get("start") or ""))
        if not when or abs((when - start).total_seconds()) >= 60:
            continue
        if email or _matches_phone(booking, phone):
            return booking
    return None


def _missing_requirements(arguments: Dict[str, Any], config: Dict[str, Any]) -> List[str]:
    """Which required details the caller has not given yet."""
    email = (arguments.get("email") or "").strip()
    phone = (arguments.get("phone") or "").strip()
    service = (arguments.get("service") or "").strip()
    notes = (arguments.get("notes") or "").strip()

    missing: List[str] = []
    # The floor, whatever the owner configured.
    if not email and not phone:
        missing.append("an email address or a phone number")
    if config.get("require_email") and not email:
        missing.append("their email address")
    if config.get("require_phone") and not phone:
        missing.append("their phone number")
    if config.get("require_service") and not service:
        missing.append("what the appointment is for")
    return missing


def _cutoff_blocks(start: datetime, config: Dict[str, Any]) -> Optional[str]:
    """Is this booking too close to now to be changed? Returns a reason or None."""
    try:
        hours = float(config.get("change_cutoff_hours") or 0)
    except (TypeError, ValueError):
        return None
    if hours <= 0:
        return None
    remaining = (start - datetime.now(timezone.utc)).total_seconds() / 3600.0
    if remaining >= hours:
        return None
    pretty = f"{int(hours)} hours" if hours >= 1 else f"{int(hours * 60)} minutes"
    return (f"TOO LATE TO CHANGE — that appointment is within {pretty} of starting, "
            f"so it can't be moved or cancelled here. Tell them to call the office.")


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


# Cal.com checks that the attendee's domain can actually receive mail, and
# refuses the booking if it cannot — a domain with no MX record, or a null MX
# (RFC 7505, as example.com publishes). Observed live 2026-08-06 on
# test@test.com, which has no MX at all.
_BAD_EMAIL_MARKERS = (
    "email_domain_cannot_receive_mail",
    "cannot receive mail",
    "invalid_email",
    "email must be an email",
)


def _is_undeliverable_email(body: str) -> bool:
    """Does this 4xx mean 'that email address is no good' rather than 'we are
    broken'?

    The distinction is the difference between a fixable problem and a dead end.
    A visitor gave test@test.com, Cal.com refused it, and the generic failure
    path told them to call the practice — so when they asked "why?" and "what's
    the error?" the assistant had nothing to say, because the reason had been
    logged and thrown away. They needed six words: that address doesn't work,
    give me another.
    """
    low = (body or "").lower()
    return any(m in low for m in _BAD_EMAIL_MARKERS)


def _without_held_slots(event_type_id, slots: List[datetime],
                        start: datetime, end: datetime) -> List[datetime]:
    """Drop times already held for an undelivered booking.

    Fails OPEN: if the queue cannot be read, availability is whatever Cal.com
    said. The worst case is a double booking Cal.com itself will then refuse
    honestly; failing closed would hide real availability from every caller
    because one table was briefly unreadable.
    """
    if not slots or not event_type_id:
        return slots
    try:
        from app.services.pending_bookings import held_slots
        held = held_slots(int(event_type_id), start, end)
    except Exception as e:
        logger.warning(f"[CalCom] could not check held slots: {e}")
        return slots
    if not held:
        return slots
    return [s for s in slots
            if not any(abs((s - h).total_seconds()) < 60 for h in held)]


def check_availability(arguments: Dict[str, Any], context, conn: Dict[str, Any]) -> str:
    """Is the requested slot bookable? Answer in prose, with alternatives."""
    tz_name = (context.timezone or "UTC").strip()
    requested = _caller_time(arguments.get("startDateTime", ""), tz_name)
    if not requested:
        return (
            "COULD NOT READ THE TIME — ask the person to say the day and time "
            "again, then try once more."
        )

    window_start = requested - timedelta(hours=_ALTERNATIVE_WINDOW_HOURS)
    window_end = requested + timedelta(hours=_ALTERNATIVE_WINDOW_HOURS)
    slots = _get_slots(conn, window_start, window_end)

    if slots is None:
        # A READ that timed out is almost always brief. Measured against the
        # live API: median 0.89s, p90 2.6s, nothing over the 6s budget in 14
        # calls — yet on 2026-08-07 two attempts 6s apart both blew straight
        # past it, and the assistant treated that as permanent. It offered to
        # "forward your details to the clinic" three times while the caller
        # asked "why can't you book it", and never once offered to try again.
        return (
            "TEMPORARILY UNAVAILABLE — the calendar did not answer in time. This is "
            "usually brief. Tell them it is taking a moment and you will try again, "
            "then CALL check_availability ONCE MORE. Only if that also fails should "
            "you apologise and offer to take their details."
        )

    # A slot someone is already waiting on counts as TAKEN. When Cal.com was
    # unreachable we may have held a booking for a caller and not yet delivered
    # it — offering that time to the next person would create exactly the
    # double booking the queue exists to avoid. Cal.com does not know about it
    # yet, so this is the only place that can.
    slots = _without_held_slots((conn.get("config") or {}).get("event_type_id"),
                                slots, window_start, window_end)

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


def _hold_for_later(conn: Dict[str, Any], context, start: datetime,
                    tz_name: str, arguments: Dict[str, Any]) -> Optional[str]:
    """Hold a booking the provider could not take, or return None.

    Returns None — meaning "tell them we could not book" — unless we can show
    the slot was free. The evidence is a cached availability read: if we never
    saw this time free, holding it is a promise made blind, and a caller who
    turns up to an appointment that was never made is worse off than one who
    was asked to phone.
    """
    config = conn.get("config") or {}
    event_type_id = config.get("event_type_id")
    if not event_type_id:
        return None

    window_start = start - timedelta(hours=_ALTERNATIVE_WINDOW_HOURS)
    window_end = start + timedelta(hours=_ALTERNATIVE_WINDOW_HOURS)
    cached, age = _read_slots_cache(_slots_cache_key(event_type_id, window_start, window_end))
    was_free = bool(cached) and any(
        abs((slot - start).total_seconds()) < 60 for slot in cached)
    if not was_free:
        logger.warning("[CalCom] not holding a booking for %s — no evidence the "
                       "slot was free", start)
        return None

    try:
        from app.services.pending_bookings import hold
        row = hold(
            user_id=context.user_id,
            event_type_id=int(event_type_id),
            start_at=start,
            name=(arguments.get("name") or "").strip(),
            email=(arguments.get("email") or "").strip(),
            phone=(arguments.get("phone") or "").strip(),
            notes=(arguments.get("notes") or "").strip(),
            service=(arguments.get("service") or "").strip(),
            timezone_name=tz_name,
            duration_min=arguments.get("durationMinutes"),
        )
    except Exception as e:
        logger.error("[CalCom] could not hold a booking: %s", e)
        return None

    if row is None:
        # Someone else is already waiting on this exact slot.
        return ("JUST TAKEN — that time was claimed moments ago. Apologise and "
                "offer to check another time.")

    logger.warning("[CalCom] provider unreachable — HELD a booking for %s under %s",
                   start, arguments.get("name"))
    return (f"HELD — {_fmt(start, tz_name)} is reserved for them under "
            f"{(arguments.get('name') or '').strip()}, and it will be confirmed as "
            "soon as the calendar is back. Tell them the time IS held, that the "
            "calendar is briefly unavailable so their confirmation will follow "
            "shortly, and that nobody else can take that slot in the meantime. Do "
            "NOT say it is fully booked yet, and do not offer to take a message — "
            "the booking is already made on our side.")


def _ask_for_typed_contact(context, arguments: Dict[str, Any],
                           config: Dict[str, Any]) -> None:
    """Flag that the caller should TYPE their contact details.

    Recorded on the tool context rather than returned, because the thing that
    can put a box on screen is the websocket, and a tool has no reach there.
    The turn controller picks this up after the reply and asks the client.

    Voice only. In a chat the visitor is already typing, so the string is
    already exact and a form would be an interruption for nothing.
    """
    if getattr(context, "channel", "") != "voice":
        return
    email = (arguments.get("email") or "").strip()
    phone = (arguments.get("phone") or "").strip()
    needed = []
    if not email and (config.get("require_email") or not phone):
        needed.append("email")
    if not phone and (config.get("require_phone") or not email):
        needed.append("phone")
    if not needed:
        return
    try:
        context.extra["needs_typed_contact"] = needed
    except Exception:
        pass


def book_appointment(arguments: Dict[str, Any], context, conn: Dict[str, Any]) -> str:
    """Create the booking."""
    import httpx

    secrets = conn.get("secrets") or {}
    config = conn.get("config") or {}
    api_key = secrets.get("api_key")
    event_type_id = config.get("event_type_id")
    if not api_key or not event_type_id:
        return "NOT CONNECTED — no booking system is connected. Offer to take their details instead."

    tz_name = (context.timezone or "UTC").strip()
    start = _caller_time(arguments.get("startDateTime", ""), tz_name)
    name = (arguments.get("name") or "").strip()
    if not start:
        return "COULD NOT READ THE TIME — confirm the day and time with the person, then try again."
    if not name:
        return "NEED A NAME — ask the person for their name before booking."

    # Refuse rather than book a half-complete appointment. The floor (a contact
    # detail) is what makes the booking findable later; the rest is the owner's
    # policy. Naming the missing pieces lets the assistant ask for them.
    missing = _missing_requirements(arguments, config)
    if missing:
        # On a SPOKEN call, ask for contact details in writing rather than by
        # ear. Speech-to-text is excellent at conversation and bad at exact
        # strings: a real booking was made against
        # "Raymark.foliorina@gmail.com" - plausible enough that Cal.com
        # accepted it, close enough that nobody noticed, and wrong enough that
        # the confirmation reached no one. A phone number mis-heard by one
        # digit fails the same way, silently.
        _ask_for_typed_contact(context, arguments, config)
        wanted = missing[0] if len(missing) == 1 else \
            ", ".join(missing[:-1]) + " and " + missing[-1]
        return (f"NEED MORE DETAIL — don't book yet. Ask the person for {wanted}, "
                f"then book once they've given it.")

    email = (arguments.get("email") or "").strip()
    phone = (arguments.get("phone") or "").strip()
    attendee = {
        "name": name,
        # Cal.com requires an email on the attendee. A phone-only caller gets
        # the placeholder, and the phone goes into the notes below so the
        # booking is still findable — see find_booking.
        "email": email or NO_EMAIL_PLACEHOLDER,
        "timeZone": tz_name,
    }
    if phone:
        attendee["phoneNumber"] = phone

    body = {
        "eventTypeId": int(event_type_id),
        "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),   # Cal.com wants UTC
        "attendee": attendee,
    }
    notes = (arguments.get("notes") or arguments.get("service") or "").strip()
    if phone:
        # Written into the booking as well as the attendee record: Cal.com has
        # no attendeePhone filter, so find_booking matches on what comes back,
        # and the notes are the one field guaranteed to survive.
        notes = (notes + f" | phone: {phone}").strip(" |")
    if notes:
        body["bookingFieldsResponses"] = {"notes": notes}

    version = config.get("bookings_api_version") or DEFAULT_BOOKINGS_VERSION

    def _post(payload):
        with httpx.Client(timeout=WRITE_TIMEOUT_SEC) as client:
            return client.post(f"{CALCOM_BASE}/bookings", json=payload,
                               headers=_headers(api_key, version))

    try:
        response = _post(body)
        # An address that cannot receive mail need not cost the appointment,
        # PROVIDED we can still reach them. Retry under our own deliverable
        # address, keeping what they said in the notes so the owner is not left
        # guessing, and say so plainly — a booking they believe is confirmed by
        # email when no email is coming is the silent failure we are avoiding.
        #
        # Only with a phone: without one the booking is uncontactable AND
        # unfindable (find_booking matches on email or phone), so it could
        # never be moved or cancelled. That is worse than asking again.
        if (response.status_code >= 400 and phone
                and _is_undeliverable_email(response.text[:200])
                and body["attendee"]["email"] != NO_EMAIL_PLACEHOLDER):
            logger.warning(
                "[CalCom] attendee email undeliverable — rebooking under the "
                "placeholder and keeping the caller's address in the notes")
            body["attendee"]["email"] = NO_EMAIL_PLACEHOLDER
            kept = (notes + f" | email given (undeliverable): {email}").strip(" |")
            body["bookingFieldsResponses"] = {"notes": kept}
            response = _post(body)
            if response.status_code < 400:
                return (f"BOOKED — confirmed for {_fmt(start, tz_name)} under {name}. "
                        "Their email address cannot receive mail, so NO confirmation "
                        "email was sent and none is coming — tell them that plainly, "
                        "say the appointment is booked against their phone number, "
                        "and offer to take a working email if they have one. "
                        "NEVER say a confirmation was sent, that it bounced, or that "
                        "it may be in their spam folder: nothing was ever sent, and "
                        "sending them to look for it wastes their time. If they ask "
                        "again later, give the same answer.")
    except Exception as e:
        logger.warning(f"[CalCom] booking call failed: {e}")
        # We do not actually know whether it landed. Ask, rather than telling
        # the caller it failed and leaving a ghost appointment behind.
        landed = _find_booking_at(conn, start, email, phone)
        if landed:
            logger.warning("[CalCom] booking timed out but DID land — reporting success")
            return (f"BOOKED — confirmed for {_fmt(start, tz_name)} under {name}. "
                    "Tell them it's confirmed and that they'll get an email.")
        # It did not land, and the provider is unreachable. Rather than losing
        # the booking, HOLD it and deliver it when Cal.com comes back — but
        # only when we can show the slot was free, because a promise we cannot
        # keep is worse than asking someone to call back.
        held = _hold_for_later(conn, context, start, tz_name, arguments)
        if held:
            return held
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
        if _is_undeliverable_email(detail):
            # Reached only when the placeholder retry above was not available:
            # no phone to fall back to (or the retry failed too). With neither a
            # working email nor a phone the booking would be uncontactable and
            # unfindable, so this genuinely has to be asked again.
            return ("BAD EMAIL ADDRESS — nothing was booked. The address they gave "
                    "cannot receive email, so the confirmation would never arrive "
                    "and there is no phone number to fall back on. Tell them that "
                    "address didn't work and ask for a different email OR a phone "
                    "number, then book again. This is fixable right now — do NOT "
                    "offer to pass their details to the team instead.")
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


# The schedules endpoint is versioned SEPARATELY from everything else here and
# is fussier about it: verified against a live account 2026-08-12, "2024-06-11"
# and "2024-06-14" both return 200 while "2024-08-13" and "2024-09-04" — the
# versions this file uses for bookings and slots — return 404.
DEFAULT_SCHEDULES_VERSION = "2024-06-11"


def fetch_schedule_timezone(api_key: str) -> str:
    """The timezone of the account's DEFAULT availability schedule, or "".

    Read the SCHEDULE, never /me. They are genuinely different fields and they
    disagree in practice — on the account this was built against, /me reported
    Europe/London while the schedule said Africa/Lome. Between April and
    October those are an hour apart, so seeding from /me would have booked
    every appointment an hour out for half the year, correctly and silently.
    The schedule is what Cal.com actually resolves availability against, so
    the schedule is what SoundInked has to agree with.

    Returns "" on any failure. A connection must still succeed when this does
    not — the timezone is worth having, not worth blocking setup for.
    """
    import httpx
    try:
        with httpx.Client(timeout=10) as client:
            response = client.get(
                f"{CALCOM_BASE}/schedules",
                headers=_headers(api_key, DEFAULT_SCHEDULES_VERSION),
            )
        if response.status_code != 200:
            logger.info(f"[Calcom] schedules returned HTTP {response.status_code}")
            return ""
        payload = response.json()
        schedules = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(schedules, list) or not schedules:
            return ""
        # An account may hold several schedules; the default one is the one an
        # event type uses unless it was pointed elsewhere.
        chosen = next(
            (s for s in schedules if isinstance(s, dict) and s.get("isDefault")),
            schedules[0] if isinstance(schedules[0], dict) else {},
        )
        return (chosen.get("timeZone") or "").strip()
    except Exception as e:
        logger.info(f"[Calcom] could not read the schedule timezone: {e}")
        return ""


def _describe_location(locations: Any) -> str:
    """Where the appointment happens, in words an owner will recognise.

    Surfaced when they pick an event type because Cal.com defaults every new
    one to a VIDEO CALL, and a dental practice booking in-person visits does
    not notice until a patient emails asking why they were sent a meeting link.
    The setting lives in Cal.com; the least we can do is show it at the moment
    they are choosing.
    """
    if not isinstance(locations, list) or not locations:
        return ""
    first = locations[0]
    if not isinstance(first, dict):
        return ""
    kind = (first.get("type") or "").lower()
    if "integration" in kind or first.get("integration"):
        name = (first.get("integration") or "video call").replace("-", " ")
        return "video call" if "cal video" in name else name
    if "inperson" in kind.replace("_", "") or first.get("address"):
        return "in person"
    if "phone" in kind:
        return "phone call"
    if "link" in kind:
        return "a link"
    if "attendee" in kind:
        return "the attendee's choice"
    return ""


def _parse_event_types(payload: Any) -> List[Dict[str, Any]]:
    """Pull event types out of whatever /v2/event-types returned.

    Same tolerance as _parse_slots and for the same reason: Cal.com has shipped
    both a flat list under `data` and a grouped shape (`eventTypeGroups` ->
    `eventTypes`, one group per profile or team). Accept both, because a rigid
    parser here would silently offer an EMPTY list, and an empty list is what
    tells the caller "this account has no event types" — the most misleading
    possible answer.
    """
    if isinstance(payload, dict):
        payload = payload.get("data", payload)

    raw: List[Any] = []
    if isinstance(payload, list):
        raw = payload
    elif isinstance(payload, dict):
        groups = payload.get("eventTypeGroups") or payload.get("groups") or []
        if isinstance(groups, list):
            for group in groups:
                if isinstance(group, dict):
                    raw.extend(group.get("eventTypes") or [])
        if not raw and isinstance(payload.get("eventTypes"), list):
            raw = payload["eventTypes"]

    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            event_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        out.append({
            "id": event_id,
            "title": item.get("title") or item.get("slug") or f"Event {event_id}",
            "slug": item.get("slug") or "",
            "length_minutes": item.get("lengthInMinutes") or item.get("length") or 0,
            "hidden": bool(item.get("hidden")),
            "location": _describe_location(item.get("locations")),
        })
    return out


def _is_definitely_empty(payload: Any) -> bool:
    """True only when Cal.com clearly said "this account has none".

    Needed because "parsed to nothing" has two very different causes: an empty
    account, and a response shape we don't recognise. Treating the second as
    the first would let an unrecognised shape REJECT a valid event type and
    lock people out of connecting at all.
    """
    if isinstance(payload, dict):
        payload = payload.get("data", payload)
    if isinstance(payload, list):
        return not payload
    if isinstance(payload, dict):
        for key in ("eventTypeGroups", "groups", "eventTypes"):
            if key in payload:
                value = payload[key]
                if not isinstance(value, list):
                    return False
                # Groups present but every one of them empty still means none.
                return all(
                    not (g.get("eventTypes") or []) for g in value if isinstance(g, dict)
                ) if key != "eventTypes" else not value
    return False


def list_event_types(api_key: str) -> Optional[List[Dict[str, Any]]]:
    """The event types this key can actually book.

    Returns None when we could NOT ask (network, auth, an API shape we don't
    recognise) and a list when we could. That distinction is the whole point:
    None must never be read as "you have no event types", because callers use
    this to REJECT an id, and rejecting on a failed lookup would turn a Cal.com
    blip into "you cannot connect at all".
    """
    import httpx

    for version in (DEFAULT_EVENT_TYPES_VERSION, DEFAULT_BOOKINGS_VERSION):
        try:
            with httpx.Client(timeout=SETUP_TIMEOUT_SEC) as client:
                response = client.get(
                    f"{CALCOM_BASE}/event-types", headers=_headers(api_key, version)
                )
        except Exception as e:
            logger.warning(f"[CalCom] event-types call failed: {e}")
            return None
        if response.status_code != 200:
            logger.warning(
                f"[CalCom] event-types HTTP {response.status_code}: {response.text[:160]}")
            continue
        try:
            payload = response.json()
        except Exception:
            continue
        parsed = _parse_event_types(payload)
        if parsed:
            return parsed
        # A 200 that parsed to nothing is only believable when Cal.com plainly
        # returned an empty container. Anything else is a shape we don't know,
        # so try the other version rather than reporting "you have none".
        if _is_definitely_empty(payload):
            return []
    return None


def event_type_exists(api_key: str, event_type_id: int) -> Optional[bool]:
    """Whether this key can book that event type. None = we couldn't tell.

    Exists because a stale id is INVISIBLE until a real visitor asks for an
    appointment: the key verifies, the connection goes green, and every booking
    lookup then 404s inside a live conversation. That is exactly how
    event type 2193571 stayed broken after it was deleted and recreated.
    """
    types = list_event_types(api_key)
    if types is None:
        return None
    return any(t["id"] == int(event_type_id) for t in types)


# ── Finding, moving and cancelling an existing booking ───────────────────
#
# Cal.com identifies a booking by a UID like "137z8gkVkuFBvdupC2KBY9". Nobody
# says that out loud, so the caller is found by the contact detail they booked
# with, and the assistant reads the appointment back before touching it.
#
# Email is a first-class Cal.com filter. Phone is NOT — there is no
# attendeePhone parameter — so a phone lookup pulls the event type's upcoming
# bookings and matches locally on the attendee record and the notes, which is
# where book_appointment puts it.

def _digits(value: str) -> str:
    """Compare phone numbers by digits only: +63 917 123 4567, 09171234567 and
    (0917) 123-4567 are all the same person."""
    return "".join(ch for ch in (value or "") if ch.isdigit())


def _upcoming(conn: Dict[str, Any], params: Dict[str, str]) -> Optional[List[Dict[str, Any]]]:
    """GET /v2/bookings with `params`. None means the call itself failed."""
    import httpx

    secrets = conn.get("secrets") or {}
    config = conn.get("config") or {}
    api_key = secrets.get("api_key")
    if not api_key:
        return None
    version = config.get("bookings_api_version") or DEFAULT_BOOKINGS_VERSION
    query = dict(params)
    query.setdefault("afterStart", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    try:
        response = _get_with_one_retry(
            f"{CALCOM_BASE}/bookings", query, _headers(api_key, version),
            settings.VOICE_TOOL_TIMEOUT_SEC)
        if response.status_code >= 400:
            logger.warning(f"[CalCom] bookings HTTP {response.status_code}: {response.text[:200]}")
            return None
        rows = response.json().get("data") or []
    except Exception as e:
        logger.warning(f"[CalCom] bookings call failed: {e}")
        return None

    # A cancelled booking is not something to offer to move.
    return [b for b in rows
            if str(b.get("status", "")).lower() not in ("cancelled", "rejected")]


def _matches_phone(booking: Dict[str, Any], phone: str) -> bool:
    want = _digits(phone)
    if not want:
        return False
    haystack = []
    for att in booking.get("attendees") or []:
        haystack.append(att.get("phoneNumber") or "")
    responses = booking.get("bookingFieldsResponses") or {}
    if isinstance(responses, dict):
        haystack.extend(str(v) for v in responses.values())
    haystack.append(str(booking.get("description") or ""))
    # Suffix match: a caller may give a local number for one stored with a
    # country code, or the reverse.
    return any(want in _digits(h) or (_digits(h) and _digits(h).endswith(want[-9:]))
               for h in haystack if h)


def _matches_email(booking: Dict[str, Any], email: str) -> bool:
    """Does this booking belong to that address, INCLUDING one we replaced?

    When an address cannot receive mail we book under NO_EMAIL_PLACEHOLDER and
    write what the caller actually said into the notes. Searching Cal.com by
    attendeeEmail therefore misses their own booking — which is exactly what
    happened on a live smoke test: booked under the placeholder, then
    "NO BOOKING FOUND" when the caller offered the address they had given.
    """
    want = (email or "").strip().lower()
    if not want:
        return False
    haystack = [att.get("email") or "" for att in booking.get("attendees") or []]
    responses = booking.get("bookingFieldsResponses") or {}
    if isinstance(responses, dict):
        haystack.extend(str(v) for v in responses.values())
    haystack.append(str(booking.get("description") or ""))
    return any(want in h.lower() for h in haystack if h)


def find_booking(arguments: Dict[str, Any], context, conn: Dict[str, Any]) -> str:
    """Look up a caller's upcoming appointments by email or phone."""
    config = conn.get("config") or {}
    event_type_id = config.get("event_type_id")
    tz_name = (context.timezone or "UTC").strip()
    email = (arguments.get("email") or "").strip()
    phone = (arguments.get("phone") or "").strip()

    if not email and not phone:
        return ("NEED A CONTACT — ask whether they booked with an email address or a "
                "phone number, then look again.")

    if email:
        rows = _upcoming(conn, {"attendeeEmail": email})
        # Nothing under that address does not mean nothing exists: their
        # booking may be held under the placeholder because the address they
        # gave could not receive mail. Their real one is in the notes.
        if rows is not None and not rows:
            everything = _upcoming(conn, {"eventTypeId": str(event_type_id)})
            if everything is not None:
                rows = [b for b in everything if _matches_email(b, email)]
    else:
        rows = _upcoming(conn, {"eventTypeId": str(event_type_id)})
        if rows is not None:
            rows = [b for b in rows if _matches_phone(b, phone)]

    if rows is None:
        # Same reasoning as check_availability: a timed-out READ is transient,
        # and telling someone their appointment cannot be found — when it very
        # probably can, a second later — is the wrong answer twice over.
        return ("TEMPORARILY UNAVAILABLE — the diary did not answer in time, which is "
                "usually brief. Say you will try again, then CALL find_booking ONCE "
                "MORE. Only if that also fails should you offer to take a message. Do "
                "NOT tell them they have no appointment — this says nothing about "
                "whether one exists.")
    if not rows:
        # A lookup that matched nothing is NOT proof there is no appointment,
        # and the difference is not academic. On a live smoke test the model
        # read this as licence to say "I never completed a booking for Friday"
        # — about an appointment that existed, that it had booked itself
        # minutes earlier, and that was still sitting on the calendar. The
        # caller would have walked away believing they had no appointment
        # while the practice held the slot.
        other = "phone number" if email else "email address"
        return (f"NOTHING MATCHED that detail — this does NOT mean they have no "
                f"appointment, only that nothing came back for what they just gave. "
                f"Ask for the {other} they booked with and look again. NEVER tell them "
                f"they have no booking, and never say you did not book one.")

    rows = sorted(rows, key=lambda b: str(b.get("start") or ""))[:5]
    lines = []
    for b in rows:
        when = _to_utc(str(b.get("start") or ""))
        lines.append(f"{_fmt(when, tz_name) if when else b.get('start')} (ref {b.get('uid')})")
    listing = "; ".join(lines)
    # The way OUT of confirmation matters as much as the instruction to confirm.
    # This used to end flatly with "ask them to confirm BEFORE moving or
    # cancelling anything" — which re-fired on EVERY call. The caller said "yes,
    # move it", the model looked the booking up again to get the ref, was told
    # once more to ask for confirmation, and asked again. Observed looping until
    # the conversation was abandoned, with nothing ever moved or cancelled.
    # Anything said here has to tell the model when it is DONE confirming.
    if len(rows) == 1:
        return (f"FOUND — {listing}. If they have NOT confirmed this is the right "
                f"appointment yet, read the date and time back and get a clear yes. "
                f"If they have ALREADY confirmed it, do not ask again — call "
                f"reschedule_appointment or cancel_appointment NOW with that ref.")
    return (f"FOUND {len(rows)} — {listing}. Ask which one they mean and read its date "
            f"and time back. Once they have said which and confirmed it, do not ask "
            f"again — call reschedule_appointment or cancel_appointment with that ref.")


def _blocked_by_cutoff(conn: Dict[str, Any], config: Dict[str, Any], uid: str) -> Optional[str]:
    """Is the EXISTING appointment too close to start to be touched?"""
    existing = _upcoming(conn, {"eventTypeId": str(config.get("event_type_id"))}) or []
    current = next((b for b in existing if str(b.get("uid")) == uid), None)
    if not current:
        return None
    start = _to_utc(str(current.get("start") or ""))
    return _cutoff_blocks(start, config) if start else None


def reschedule_appointment(arguments: Dict[str, Any], context, conn: Dict[str, Any]) -> str:
    """Move an existing booking to a new time."""
    import httpx

    secrets = conn.get("secrets") or {}
    config = conn.get("config") or {}
    api_key = secrets.get("api_key")
    if not api_key:
        return "NOT CONNECTED — no booking system is connected. Offer to take their details instead."

    tz_name = (context.timezone or "UTC").strip()
    uid = (arguments.get("bookingUid") or "").strip()
    new_start = _caller_time(arguments.get("newStartDateTime", ""), tz_name)
    if not uid:
        return ("NEED THE BOOKING — look the appointment up first and confirm it with the "
                "person before moving it.")
    if not new_start:
        return "COULD NOT READ THE NEW TIME — confirm the new day and time, then try again."

    blocked = _blocked_by_cutoff(conn, config, uid)
    if blocked:
        return blocked

    version = config.get("bookings_api_version") or DEFAULT_BOOKINGS_VERSION
    body = {"start": new_start.strftime("%Y-%m-%dT%H:%M:%SZ")}
    reason = (arguments.get("reason") or "").strip()
    if reason:
        body["reschedulingReason"] = reason
    try:
        with httpx.Client(timeout=WRITE_TIMEOUT_SEC) as client:
            response = client.post(
                f"{CALCOM_BASE}/bookings/{uid}/reschedule",
                json=body, headers=_headers(api_key, version),
            )
    except Exception as e:
        logger.warning(f"[CalCom] reschedule call failed: {e}")
        return ("UNAVAILABLE — the booking system didn't respond, so NOTHING was changed "
                "and their original appointment still stands. Offer to take their details.")

    if response.status_code >= 400:
        detail = response.text[:200]
        logger.warning(f"[CalCom] reschedule HTTP {response.status_code}: {detail}")
        if response.status_code == 409 or _is_slot_conflict(detail):
            return ("NEW TIME JUST TAKEN — the original appointment is UNCHANGED. "
                    "Apologise and offer another time.")
        return ("COULD NOT MOVE IT — nothing was changed and the original appointment "
                "still stands. Apologise and offer to take their details.")

    return (f"MOVED — now {_fmt(new_start, tz_name)}. Tell them it is changed and that "
            f"they will get a new confirmation email.")


def cancel_appointment(arguments: Dict[str, Any], context, conn: Dict[str, Any]) -> str:
    """Cancel an existing booking."""
    import httpx

    secrets = conn.get("secrets") or {}
    config = conn.get("config") or {}
    api_key = secrets.get("api_key")
    if not api_key:
        return "NOT CONNECTED — no booking system is connected. Offer to take their details instead."

    uid = (arguments.get("bookingUid") or "").strip()
    if not uid:
        return ("NEED THE BOOKING — look the appointment up first and confirm it with the "
                "person before cancelling it.")

    blocked = _blocked_by_cutoff(conn, config, uid)
    if blocked:
        return blocked

    version = config.get("bookings_api_version") or DEFAULT_BOOKINGS_VERSION
    reason = (arguments.get("reason") or "Cancelled by the caller").strip()
    try:
        with httpx.Client(timeout=WRITE_TIMEOUT_SEC) as client:
            response = client.post(
                f"{CALCOM_BASE}/bookings/{uid}/cancel",
                json={"cancellationReason": reason}, headers=_headers(api_key, version),
            )
    except Exception as e:
        logger.warning(f"[CalCom] cancel call failed: {e}")
        return ("UNAVAILABLE — the booking system didn't respond, so the appointment is "
                "STILL BOOKED. Tell them it was not cancelled and offer to take a message.")

    if response.status_code >= 400:
        logger.warning(f"[CalCom] cancel HTTP {response.status_code}: {response.text[:200]}")
        return ("COULD NOT CANCEL — the appointment is STILL BOOKED. Tell them it was not "
                "cancelled and offer to take their details.")

    return "CANCELLED — tell them it is cancelled and they will get a confirmation email."

