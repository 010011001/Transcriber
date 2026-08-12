"""The business's timezone: one value, one place, known provenance.

There used to be three independent answers to "what time is it for this
business", and all three were UTC for everyone:

  profiles.timezone        in-app voice and chat — hardcoded 'UTC' at signup by
                           handle_new_user(), with no route able to change it
  config.theme.timezone    the website widget — a separate store, no UI wrote it
  the Cal.com schedule     never read, and the only one that actually decides
                           when a booking lands

So "tomorrow at 2pm" resolved in UTC regardless of where the business was, the
booking succeeded, and it landed at the wrong hour. This module makes
profiles.timezone the single answer and records where it came from, so a value
someone chose deliberately is not overwritten by a later sync.

PRECEDENCE: user > calcom > browser > default.
"""
import logging
from typing import Dict, Optional
from zoneinfo import ZoneInfo, available_timezones

logger = logging.getLogger(__name__)

SOURCE_USER = "user"
SOURCE_CALCOM = "calcom"
SOURCE_BROWSER = "browser"
SOURCE_DEFAULT = "default"

# Higher wins. A source not listed here scores -1 and therefore never
# overwrites anything, which is the safe direction for an unknown value.
#
# CAL.COM OUTRANKS THE OWNER, which looks backwards until you follow a booking
# through. Cal.com is the system of record: it checks availability against its
# own schedule's timezone, it creates the appointment, and it sends the
# confirmation. SoundInked only decides how to READ "tomorrow at 2pm" and what
# to put in attendee.timeZone on the way out.
#
# So an override here could never fix a wrong Cal.com schedule — the owner's
# calendar would still render in the schedule's zone and their availability
# would still be checked against it. All the override could change is the time
# printed on the customer's email, which makes the underlying problem HARDER to
# see while leaving it in place. One place to set this, and it is Cal.com.
_PRECEDENCE = {
    SOURCE_CALCOM: 3,
    SOURCE_USER: 2,
    SOURCE_BROWSER: 1,
    SOURCE_DEFAULT: 0,
}

FALLBACK = "UTC"

# available_timezones() walks the tzdata files, which is far too slow to do per
# request. The set is fixed for the life of the process.
_VALID: Optional[frozenset] = None


def valid_timezones() -> frozenset:
    global _VALID
    if _VALID is None:
        try:
            _VALID = frozenset(available_timezones())
        except Exception as e:                      # pragma: no cover - tzdata missing
            logger.error(f"[Timezone] could not load the zone list: {e}")
            _VALID = frozenset({"UTC"})
    return _VALID


def is_valid(name: str) -> bool:
    """Is this a real IANA zone?

    Checked against the same database ZoneInfo will use, because a name that
    passes here and raises there would be worse than useless: the value would
    store fine and blow up later inside a booking.
    """
    name = (name or "").strip()
    if not name or name not in valid_timezones():
        return False
    try:
        ZoneInfo(name)
        return True
    except Exception:
        return False


def business_timezone(profile: Optional[Dict]) -> str:
    """The timezone to resolve a business's wall-clock times in.

    Takes an already-fetched profile so the common paths — which have one in
    hand — do not pay for a round trip. Anything unreadable falls back to UTC
    rather than raising: a wrong hour is bad, a 500 mid-conversation is worse.
    """
    try:
        name = ((profile or {}).get("timezone") or "").strip()
    except Exception:
        return FALLBACK
    return name if is_valid(name) else FALLBACK


def record_timezone(user_id: str, timezone_name: str, source: str) -> bool:
    """Store a timezone if `source` outranks whatever set the current value.

    Returns True when written. False means either the value was rejected or a
    higher-precedence source owns the field — a Cal.com resync must never undo
    the owner's own correction, because silently reverting the person who
    noticed the bug is worse than the bug.
    """
    if not user_id:
        return False

    timezone_name = (timezone_name or "").strip()
    if not is_valid(timezone_name):
        # Deliberately NOT falling back to UTC here. Writing UTC on a bad value
        # would quietly recreate the defect this module exists to remove.
        logger.warning(
            f"[Timezone] refusing to store unusable zone {timezone_name!r} "
            f"(source={source}) — leaving the existing value alone"
        )
        return False

    incoming = _PRECEDENCE.get(source, -1)
    if incoming < 0:
        logger.warning(f"[Timezone] unknown source {source!r} — ignoring")
        return False

    from app.services.supabase_client import get_supabase_client

    try:
        client = get_supabase_client()
        rows = (
            client.from_("profiles").select("timezone, timezone_source")
            .eq("id", user_id).limit(1).execute().data or []
        )
        if rows:
            current_source = (rows[0].get("timezone_source") or SOURCE_DEFAULT)
            if _PRECEDENCE.get(current_source, 0) > incoming:
                logger.info(
                    f"[Timezone] keeping {rows[0].get('timezone')!r} "
                    f"(set by {current_source}) over {timezone_name!r} from {source}"
                )
                return False
            if rows[0].get("timezone") == timezone_name and current_source == source:
                return False        # nothing to do; skip the write

        client.from_("profiles").update({
            "timezone": timezone_name,
            "timezone_source": source,
        }).eq("id", user_id).execute()
        logger.info(f"[Timezone] {user_id} -> {timezone_name} (source={source})")
        return True
    except Exception as e:
        logger.warning(f"[Timezone] could not store {timezone_name!r}: {e}")
        return False
