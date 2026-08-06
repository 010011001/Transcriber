"""Two ways a booking conversation could never finish.

Both were caught driving a real Cal.com connection through a full
book -> reschedule -> cancel conversation. Availability checks looked perfect
throughout; the booking simply never happened, and the replies read as if it
had nearly worked.
"""
from datetime import datetime, timezone

import pytest

import app.services.voice_tools.providers.calcom as cal
from app.services.voice_tools.base import ToolContext


CTX = ToolContext(user_id="owner-1", timezone="Europe/London", channel="chat", surface="widget")
CONN = {"secrets": {"api_key": "cal_live_x"}, "config": {"event_type_id": 42}}


class _Resp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self._payload = payload
        self.text = text or str(payload or "")

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


@pytest.fixture
def http(monkeypatch):
    state = {"payload": None, "status": 200, "sent": {}}

    class _Client:
        def __init__(self, timeout=None): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False

        def get(self, url, params=None, headers=None):
            state["sent"] = {"url": url, "params": params}
            return _Resp(state["status"], state["payload"])

        def post(self, url, json=None, headers=None):
            state["sent"] = {"url": url, "json": json}
            # response.text IS the body — the error reason lives there, and the
            # code reads it to tell a fixable problem from a broken one. A stub
            # that returns "err" would hide every one of those branches.
            import json as _json
            return _Resp(state["status"], state["payload"],
                         text=_json.dumps(state["payload"]) if state["payload"] else "")

    import httpx
    monkeypatch.setattr(httpx, "Client", _Client, raising=False)
    return state


# ── "Any extra notes" could never be satisfied ─────────────────────────────

def test_no_notes_still_books(http):
    """The loop: caller says "no extra notes" -> model sends notes="" ->
    server says NEED MORE DETAIL -> model asks again. Observed three times in
    one conversation without ever booking."""
    http["payload"] = {"data": {"uid": "abc123", "start": "2026-08-10T09:00:00Z"}}
    conn = {"secrets": {"api_key": "k"},
            "config": {"event_type_id": 42, "require_notes": True}}
    out = cal.book_appointment(
        {"startDateTime": "2026-08-10T10:00:00+01:00", "name": "Test Harness",
         "email": "h@example.com", "notes": ""},
        CTX, conn)
    assert "NEED MORE DETAIL" not in out, "someone with nothing to add can never book"


def test_notes_is_not_a_blocking_requirement():
    assert "require_notes" not in cal.BOOKING_REQUIREMENT_KEYS


def test_the_answerable_requirements_still_block():
    """Removing notes must not have loosened the others."""
    config = {"require_email": True, "require_phone": True, "require_service": True}
    missing = cal._missing_requirements({"name": "A"}, config)
    assert any("email" in m for m in missing)
    assert any("phone" in m for m in missing)
    assert any("appointment is for" in m for m in missing)


def test_a_contact_detail_is_still_mandatory():
    """Not configurable: without one the booking can never be found again."""
    missing = cal._missing_requirements({"name": "A"}, {})
    assert any("email address or a phone number" in m for m in missing)


# ── The model inventing timezones ──────────────────────────────────────────

def test_the_models_timezone_is_ignored():
    """Observed in ONE conversation: America/Chicago, then America/New_York,
    then UTC — three different instants for the same spoken "10am"."""
    business = "Europe/London"      # BST in August = UTC+1
    got = cal._caller_time("2026-08-10T10:00:00-05:00", business)
    assert got == datetime(2026, 8, 10, 9, 0, tzinfo=timezone.utc), \
        "the model's invented offset moved the appointment"


@pytest.mark.parametrize("claimed", [
    "2026-08-10T10:00:00-05:00",   # America/Chicago
    "2026-08-10T10:00:00-04:00",   # America/New_York
    "2026-08-10T10:00:00+00:00",   # UTC
    "2026-08-10T10:00:00+08:00",   # Asia/Manila
    "2026-08-10T10:00:00",         # no offset at all
])
def test_same_wall_clock_means_the_same_appointment(claimed):
    """Whatever it claims, "10am" is 10am at the business."""
    assert cal._caller_time(claimed, "Europe/London") == \
        datetime(2026, 8, 10, 9, 0, tzinfo=timezone.utc)


def test_times_from_calcom_are_left_alone():
    """Cal.com's own times are authoritative — reinterpreting them would move
    every slot it reports back to us."""
    assert cal._to_utc("2026-08-10T14:00:00Z") == \
        datetime(2026, 8, 10, 14, 0, tzinfo=timezone.utc)


def test_availability_checks_the_business_hour(http):
    """The bug's real damage: it reported "10:00 AM is available" having
    actually checked 15:00, so a booking would land five hours out."""
    http["payload"] = {"data": {"slots": {}}}
    cal.check_availability(
        {"startDateTime": "2026-08-10T10:00:00-05:00", "timeZone": "America/Chicago"},
        CTX, CONN)
    window_start = http["sent"]["params"]["start"]
    assert window_start.startswith("2026-08-10T"), window_start
    # 10:00 London (BST) is 09:00Z; the window brackets it, so it must open
    # well before the 15:00Z the invented zone would have produced.
    assert int(window_start[11:13]) < 15


def test_the_reply_is_worded_in_the_business_timezone(http):
    """It used to format in the invented zone, which made the wrong answer
    look right."""
    http["payload"] = {"data": {"slots": {
        "2026-08-10": [{"time": "2026-08-10T09:00:00Z"}]}}}
    out = cal.check_availability(
        {"startDateTime": "2026-08-10T10:00:00-05:00", "timeZone": "America/Chicago"},
        CTX, CONN)
    assert "10:00 AM" in out, out       # 09:00Z rendered as 10:00 London


# ── Reschedule stalled instead of acting ───────────────────────────────────

def test_reschedule_does_not_demand_a_prior_availability_check():
    """Observed: after find_booking and an explicit "yes, move it", the model
    re-ran find_booking and re-asked for confirmation instead of moving
    anything — twice. The description listed FOUR preconditions including a
    check_availability on the new slot, which the server does not need: a taken
    slot is reported without touching the original booking."""
    from app.services.voice_tools.providers.booking import _RESCHEDULE_APPOINTMENT
    text = _RESCHEDULE_APPOINTMENT.description.lower()
    assert "do not need to check availability" in text


def test_a_taken_slot_leaves_the_original_booking_alone(http):
    """The safety net that makes the precondition unnecessary."""
    http["status"] = 409
    http["payload"] = {"error": "already has booking"}
    out = cal.reschedule_appointment(
        {"bookingUid": "abc", "newStartDateTime": "2026-08-10T11:30:00+01:00"},
        CTX, CONN)
    assert "UNCHANGED" in out
    assert "TAKEN" in out


def test_an_unreachable_calcom_says_nothing_moved(http, monkeypatch):
    """Silence must never read as success — the caller would arrive at the
    wrong time."""
    import httpx

    class _Boom:
        def __init__(self, timeout=None): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, *a, **kw): raise RuntimeError("down")

    monkeypatch.setattr(httpx, "Client", _Boom, raising=False)
    out = cal.reschedule_appointment(
        {"bookingUid": "abc", "newStartDateTime": "2026-08-10T11:30:00+01:00"},
        CTX, CONN)
    assert "still stands" in out.lower() or "nothing was changed" in out.lower()


# ── find_booking told the model to confirm, forever ────────────────────────

def test_find_booking_gives_the_model_a_way_out_of_confirming(http):
    """It used to end flatly with "ask them to confirm BEFORE moving or
    cancelling". That re-fired on EVERY call: caller says "yes, move it",
    model re-looks-up to get the ref, is told to confirm again, asks again.
    Nothing was ever moved or cancelled."""
    http["payload"] = {"data": [{"uid": "abc", "start": "2026-08-10T09:00:00Z",
                                 "attendees": [{"email": "h@example.com"}]}]}
    out = cal.find_booking({"email": "h@example.com"}, CTX, CONN)
    assert "FOUND" in out
    assert "ALREADY confirmed" in out, "no exit from the confirmation loop"
    assert "do not ask again" in out


def test_the_multi_booking_case_also_terminates(http):
    http["payload"] = {"data": [
        {"uid": "a", "start": "2026-08-10T09:00:00Z", "attendees": [{"email": "h@example.com"}]},
        {"uid": "b", "start": "2026-08-11T09:00:00Z", "attendees": [{"email": "h@example.com"}]},
    ]}
    out = cal.find_booking({"email": "h@example.com"}, CTX, CONN)
    assert "do not ask" in out.lower()


# ── The strings the model reads must be readable ───────────────────────────

def test_no_mojibake_in_what_the_model_is_told():
    """51 double-encoded sequences were sitting in the tool results this module
    hands back — "BOOKED Ã¢â‚¬â€ confirmed for..." — which is noise in the
    model's context and leaks into replies."""
    import re
    from pathlib import Path
    src = Path("app/services/voice_tools/providers/calcom.py").read_text(encoding="utf-8")
    bad = re.compile('[\u00c3\u00c2][\u0080-\u00ff\u2000-\u206f]')
    assert not bad.findall(src), "double-encoded text is back"


# ── A fixable problem must not be reported as an outage ────────────────────

_BAD_EMAIL_400 = ('{"statusCode":400,"message":"email_domain_cannot_receive_mail",'
                  '"error":{"message":"This email address cannot receive mail"}}')


def test_an_undeliverable_email_says_what_to_do(http):
    """Live 2026-08-06: a visitor gave test@test.com (no MX record). Cal.com
    said exactly why; we logged it and returned the generic failure, so when
    they asked "why?" and "what's the error?" the assistant had nothing. They
    left with "there's none, You're useless." — over a fixable typo."""
    http["status"] = 400
    http["payload"] = {"message": "email_domain_cannot_receive_mail"}
    out = cal.book_appointment(
        {"startDateTime": "2026-08-10T10:00:00+01:00", "name": "Reymark",
         "email": "test@test.com"},
        CTX, CONN)
    assert "BAD EMAIL" in out
    assert "different email" in out.lower()
    # The old path sent them to the phone and took a message. That is the wrong
    # advice when the caller can fix this in one reply, so say so explicitly.
    assert "do not offer to pass their details" in out.lower()
    assert "fixable" in out.lower()


def test_it_is_clear_nothing_was_booked(http):
    """Ambiguity here produces a caller who thinks they have an appointment."""
    http["status"] = 400
    http["payload"] = {"message": "email_domain_cannot_receive_mail"}
    out = cal.book_appointment(
        {"startDateTime": "2026-08-10T10:00:00+01:00", "name": "R", "email": "a@b.invalid"},
        CTX, CONN)
    assert "nothing was booked" in out.lower()


@pytest.mark.parametrize("body", [
    '{"message":"email_domain_cannot_receive_mail"}',
    '{"error":{"message":"This email address cannot receive mail"}}',
    '{"message":["email must be an email"]}',
    '{"message":"invalid_email"}',
])
def test_the_shapes_cal_com_uses(body):
    assert cal._is_undeliverable_email(body)


def test_a_slot_conflict_is_not_mistaken_for_a_bad_email():
    assert not cal._is_undeliverable_email(
        '{"message":"User either already has booking at this time or is not available"}')


def test_a_genuine_failure_still_reads_as_one(http):
    """Not every 400 is the caller's fault — an unknown one must not tell them
    to change an email that was fine."""
    http["status"] = 400
    http["payload"] = {"message": "event_type_misconfigured"}
    out = cal.book_appointment(
        {"startDateTime": "2026-08-10T10:00:00+01:00", "name": "R", "email": "real@gmail.com"},
        CTX, CONN)
    assert "COULD NOT BOOK" in out
    assert "BAD EMAIL" not in out


def test_it_does_not_offer_a_route_the_owner_forbids(http):
    """Robin offered "we can proceed with just the phone number" to an owner
    whose config sets require_email — so the next book_appointment would have
    refused, and the caller would be back in a loop. Don't offer what the
    server will reject."""
    http["status"] = 400
    http["payload"] = {"message": "email_domain_cannot_receive_mail"}
    conn = {"secrets": {"api_key": "k"},
            "config": {"event_type_id": 42, "require_email": True}}
    out = cal.book_appointment(
        {"startDateTime": "2026-08-10T10:00:00+01:00", "name": "R",
         "email": "test@test.com", "phone": "555"},
        CTX, conn)
    assert "different email" in out.lower()
    assert "just a phone number" not in out.lower()


def test_phone_only_is_offered_when_the_owner_allows_it(http):
    http["status"] = 400
    http["payload"] = {"message": "email_domain_cannot_receive_mail"}
    conn = {"secrets": {"api_key": "k"},
            "config": {"event_type_id": 42, "require_email": False}}
    out = cal.book_appointment(
        {"startDateTime": "2026-08-10T10:00:00+01:00", "name": "R",
         "email": "test@test.com", "phone": "555"},
        CTX, conn)
    assert "just a phone number" in out.lower()
