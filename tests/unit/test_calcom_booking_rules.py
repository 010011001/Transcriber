"""Booking requirements, and the find/reschedule/cancel flow.

The rule that is NOT configurable: every booking must carry an email or a
phone. Without one the booking cannot be found again, so it could never be
moved or cancelled — and a missing email used to be silently replaced with
noreply@soundinked.com, producing bookings nobody was confirmed for and nobody
could look up.
"""
import pytest

from app.services.voice_tools.providers import calcom
from app.services import connection_service as CS


class _Ctx:
    user_id = "u1"
    timezone = "Asia/Manila"
    channel = "chat"
    surface = "app"


CONN = {"secrets": {"api_key": "k"}, "config": {"event_type_id": "1"}}


def _conn(**cfg):
    c = {"secrets": {"api_key": "k"}, "config": {"event_type_id": "1"}}
    c["config"].update(cfg)
    return c


# ── the floor: a contact detail is always required ─────────────────────────

def test_no_contact_at_all_is_refused():
    missing = calcom._missing_requirements({"name": "Ana"}, {})
    assert missing and "email address or a phone number" in missing[0]


def test_email_alone_satisfies_the_floor():
    assert calcom._missing_requirements({"email": "a@b.com"}, {}) == []


def test_phone_alone_satisfies_the_floor():
    assert calcom._missing_requirements({"phone": "0917 123 4567"}, {}) == []


# ── the owner's own policy ─────────────────────────────────────────────────

def test_require_email_rejects_a_phone_only_caller():
    missing = calcom._missing_requirements({"phone": "0917"}, {"require_email": True})
    assert any("email" in m for m in missing)


def test_require_phone_rejects_an_email_only_caller():
    missing = calcom._missing_requirements({"email": "a@b.com"}, {"require_phone": True})
    assert any("phone" in m for m in missing)


def test_require_service_blocks_but_notes_never_does():
    """`require_notes` used to block on an empty value, which made booking
    impossible for anyone with nothing to add: they said "no extra notes", the
    model sent notes="", the server demanded them again. "Nothing" is a real
    answer, so notes prompts once and books either way — see
    test_calcom_booking_traps.py."""
    cfg = {"require_service": True, "require_notes": True}
    missing = calcom._missing_requirements({"email": "a@b.com"}, cfg)
    assert any("what the appointment is for" in m for m in missing)
    assert not any("details they want to pass on" in m for m in missing)
    assert calcom._missing_requirements(
        {"email": "a@b.com", "service": "checkup", "notes": ""}, cfg) == []


def test_the_assistant_is_told_to_ASK_not_to_book(monkeypatch):
    """A refusal must read as 'go and ask', not as an error."""
    out = calcom.book_appointment(
        {"startDateTime": "2026-09-01T02:00:00Z", "name": "Ana"}, _Ctx(), CONN)
    assert "NEED MORE DETAIL" in out
    assert "don't book yet" in out.lower()
    assert "email address or a phone number" in out


# ── the change cutoff ──────────────────────────────────────────────────────

def test_cutoff_off_by_default():
    from datetime import datetime, timedelta, timezone
    soon = datetime.now(timezone.utc) + timedelta(minutes=10)
    assert calcom._cutoff_blocks(soon, {}) is None


def test_cutoff_blocks_a_last_minute_change():
    from datetime import datetime, timedelta, timezone
    soon = datetime.now(timezone.utc) + timedelta(minutes=30)
    msg = calcom._cutoff_blocks(soon, {"change_cutoff_hours": 2})
    assert msg and "TOO LATE TO CHANGE" in msg


def test_cutoff_allows_a_change_outside_the_window():
    from datetime import datetime, timedelta, timezone
    later = datetime.now(timezone.utc) + timedelta(hours=5)
    assert calcom._cutoff_blocks(later, {"change_cutoff_hours": 2}) is None


def test_cutoff_is_clamped_when_saved():
    """A typo like 100000 would lock every appointment forever."""
    assert CS._clean_booking_rules({"change_cutoff_hours": 100000})["change_cutoff_hours"] == 168.0
    assert CS._clean_booking_rules({"change_cutoff_hours": -5})["change_cutoff_hours"] == 0.0
    assert CS._clean_booking_rules({"change_cutoff_hours": "nonsense"})["change_cutoff_hours"] == 0.0


def test_saved_rules_are_real_booleans():
    out = CS._clean_booking_rules({"require_email": "yes", "require_phone": 0})
    assert out["require_email"] is True and out["require_phone"] is False


# ── phone matching for lookup ──────────────────────────────────────────────

@pytest.mark.parametrize("stored,given", [
    ("+63 917 123 4567", "09171234567"),
    ("09171234567", "+639171234567"),
    ("(0917) 123-4567", "917 123 4567"),
])
def test_phone_formats_match_the_same_person(stored, given):
    booking = {"attendees": [{"phoneNumber": stored}]}
    assert calcom._matches_phone(booking, given) is True


def test_a_different_number_does_not_match():
    booking = {"attendees": [{"phoneNumber": "+63 917 123 4567"}]}
    assert calcom._matches_phone(booking, "0999 888 7777") is False


def test_phone_is_found_in_the_notes_too():
    """book_appointment writes it there because Cal.com has no phone filter."""
    booking = {"attendees": [{}], "bookingFieldsResponses": {"notes": "checkup | phone: 09171234567"}}
    assert calcom._matches_phone(booking, "0917 123 4567") is True


# ── find / reschedule / cancel guardrails ──────────────────────────────────

def test_find_booking_needs_a_contact():
    out = calcom.find_booking({}, _Ctx(), CONN)
    assert "NEED A CONTACT" in out


def test_reschedule_refuses_without_a_looked_up_booking():
    out = calcom.reschedule_appointment(
        {"newStartDateTime": "2026-09-01T02:00:00Z"}, _Ctx(), CONN)
    assert "NEED THE BOOKING" in out
    assert "look the appointment up first" in out


def test_cancel_refuses_without_a_looked_up_booking():
    out = calcom.cancel_appointment({}, _Ctx(), CONN)
    assert "NEED THE BOOKING" in out


def test_reschedule_needs_a_readable_new_time():
    out = calcom.reschedule_appointment(
        {"bookingUid": "abc", "newStartDateTime": "next tuesdayish"}, _Ctx(), CONN)
    assert "COULD NOT READ THE NEW TIME" in out


def test_a_failed_reschedule_says_the_original_still_stands(monkeypatch):
    """The worst outcome is a caller believing their appointment moved when it
    did not — so every failure path must say what is still true."""
    class _Resp:
        status_code = 500
        text = "boom"

    class _Client:
        def __init__(self, *a, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, *a, **kw): return _Resp()
        def get(self, *a, **kw):
            class _R:
                status_code = 200
                @staticmethod
                def json(): return {"data": []}
            return _R()

    import httpx
    monkeypatch.setattr(httpx, "Client", _Client)
    out = calcom.reschedule_appointment(
        {"bookingUid": "abc", "newStartDateTime": "2026-09-01T02:00:00Z"}, _Ctx(), CONN)
    assert "still stands" in out.lower()


def test_a_failed_cancel_says_it_is_still_booked(monkeypatch):
    class _Resp:
        status_code = 500
        text = "boom"

    class _Client:
        def __init__(self, *a, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, *a, **kw): return _Resp()
        def get(self, *a, **kw):
            class _R:
                status_code = 200
                @staticmethod
                def json(): return {"data": []}
            return _R()

    import httpx
    monkeypatch.setattr(httpx, "Client", _Client)
    out = calcom.cancel_appointment({"bookingUid": "abc"}, _Ctx(), CONN)
    assert "STILL BOOKED" in out


def test_all_five_tools_are_registered():
    from app.services.voice_tools.providers import booking
    from app.services.voice_tools import registry
    booking.register_booking_tools()
    names = {t.name for t in registry.all_specs()} if hasattr(registry, "all_specs") else set()
    if not names:                      # registry shape differs; fall back
        names = {s.name for s in registry._REGISTRY.values()}  # type: ignore[attr-defined]
    for expected in ("check_availability", "book_appointment", "find_booking",
                     "reschedule_appointment", "cancel_appointment"):
        assert expected in names, f"{expected} not registered"
