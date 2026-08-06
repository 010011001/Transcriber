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


# ── A bad email need not cost the appointment ──────────────────────────────

@pytest.fixture
def posts(monkeypatch):
    """Records every booking POST body; replies from a queue."""
    state = {"queue": [], "bodies": []}

    class _Client:
        def __init__(self, timeout=None): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False

        def get(self, url, params=None, headers=None):
            return _Resp(200, {"data": []})

        def post(self, url, json=None, headers=None):
            import json as _json
            state["bodies"].append(json)
            status, payload = state["queue"].pop(0)
            return _Resp(status, payload, text=_json.dumps(payload))

    import httpx
    monkeypatch.setattr(httpx, "Client", _Client, raising=False)
    return state


_BAD = (400, {"message": "email_domain_cannot_receive_mail"})
_OK = (200, {"data": {"uid": "abc", "start": "2026-08-10T09:00:00Z"}})
_ARGS = {"startDateTime": "2026-08-10T10:00:00+01:00", "name": "Reymark",
         "email": "test@test.com", "phone": "555-123-4568"}


def test_a_bad_email_with_a_phone_still_books(posts):
    posts["queue"] = [_BAD, _OK]
    out = cal.book_appointment(_ARGS, CTX, CONN)
    assert "BOOKED" in out
    assert len(posts["bodies"]) == 2, "it gave up instead of retrying"
    assert posts["bodies"][1]["attendee"]["email"] == cal.NO_EMAIL_PLACEHOLDER


def test_the_caller_is_told_no_email_is_coming(posts):
    """Silently substituting would leave them waiting for a confirmation that
    never arrives — the exact silent failure this is meant to avoid."""
    posts["queue"] = [_BAD, _OK]
    out = cal.book_appointment(_ARGS, CTX, CONN)
    assert "NO confirmation" in out
    assert "phone" in out.lower()


def test_their_real_address_is_kept_for_the_owner(posts):
    """The owner should not be left guessing who booked."""
    posts["queue"] = [_BAD, _OK]
    cal.book_appointment(_ARGS, CTX, CONN)
    notes = posts["bodies"][1]["bookingFieldsResponses"]["notes"]
    assert "test@test.com" in notes
    assert "555-123-4568" in notes, "the phone must survive — find_booking needs it"


def test_no_phone_means_ask_rather_than_book_blind(posts):
    """Without either, the booking is uncontactable AND unfindable, so it could
    never be moved or cancelled."""
    posts["queue"] = [_BAD]
    out = cal.book_appointment({**_ARGS, "phone": ""}, CTX, CONN)
    assert "BAD EMAIL" in out
    assert len(posts["bodies"]) == 1, "retried with nothing to fall back on"


def test_it_does_not_retry_forever(posts):
    """If the placeholder itself is refused, that is a real failure."""
    posts["queue"] = [_BAD, _BAD]
    out = cal.book_appointment(_ARGS, CTX, CONN)
    assert "BAD EMAIL" in out
    assert len(posts["bodies"]) == 2


def test_a_good_email_is_never_swapped(posts):
    posts["queue"] = [_OK]
    cal.book_appointment({**_ARGS, "email": "real@gmail.com"}, CTX, CONN)
    assert posts["bodies"][0]["attendee"]["email"] == "real@gmail.com"
    assert len(posts["bodies"]) == 1


# ── The caller's own email must still find their booking ───────────────────

def _booking(email="noreply@soundinked.com", notes="", uid="abc"):
    return {"uid": uid, "start": "2026-08-10T09:00:00Z", "status": "accepted",
            "attendees": [{"email": email, "phoneNumber": "555-000-1234"}],
            "bookingFieldsResponses": {"notes": notes},
            "description": notes}


def test_the_address_they_gave_finds_the_placeholder_booking(monkeypatch):
    """Live smoke test: booked under the placeholder because nobody@test.com
    could not receive mail, then "NO BOOKING FOUND" when the caller offered
    nobody@test.com to move it. Their real address is in the notes."""
    stored = _booking(notes="check-up | phone: 555-000-1234 | "
                            "email given (undeliverable): nobody@test.com")

    def fake_upcoming(conn, params):
        return [] if "attendeeEmail" in params else [stored]
    monkeypatch.setattr(cal, "_upcoming", fake_upcoming)

    out = cal.find_booking({"email": "nobody@test.com"}, CTX, CONN)
    assert "FOUND" in out and "abc" in out


def test_a_stranger_still_finds_nothing(monkeypatch):
    """The fallback scans every upcoming booking, so it must not match someone
    else's — that would hand one caller another's appointment."""
    stored = _booking(notes="phone: 555-000-1234 | "
                            "email given (undeliverable): nobody@test.com")
    monkeypatch.setattr(cal, "_upcoming",
                        lambda conn, params: [] if "attendeeEmail" in params else [stored])
    out = cal.find_booking({"email": "someone.else@gmail.com"}, CTX, CONN)
    assert "NOTHING MATCHED" in out


def test_a_normal_email_lookup_does_not_scan_everything(monkeypatch):
    """The fast path must stay the fast path."""
    calls = []

    def fake_upcoming(conn, params):
        calls.append(params)
        return [_booking(email="real@gmail.com")]
    monkeypatch.setattr(cal, "_upcoming", fake_upcoming)

    cal.find_booking({"email": "real@gmail.com"}, CTX, CONN)
    assert len(calls) == 1 and "attendeeEmail" in calls[0]


def test_a_failed_lookup_is_not_reported_as_no_booking(monkeypatch):
    """_upcoming returns None when Cal.com did not answer. Treating that as
    'nothing found' would tell someone their appointment is gone during an
    outage."""
    monkeypatch.setattr(cal, "_upcoming", lambda conn, params: None)
    out = cal.find_booking({"email": "a@b.com"}, CTX, CONN)
    assert "UNAVAILABLE" in out


def test_no_match_never_licenses_denying_the_appointment(monkeypatch):
    """It said "I never completed a booking for Friday" — about an appointment
    it had made itself, still on the calendar."""
    monkeypatch.setattr(cal, "_upcoming", lambda conn, params: [])
    out = cal.find_booking({"email": "a@b.com"}, CTX, CONN)
    assert "does NOT mean they have no appointment" in out
    assert "never tell them they have no booking" in out.lower()
    assert "phone number" in out          # names the detail to ask for next


def test_it_asks_for_the_other_detail(monkeypatch):
    monkeypatch.setattr(cal, "_upcoming", lambda conn, params: [])
    out = cal.find_booking({"phone": "555"}, CTX, CONN)
    assert "email address" in out


# ── Cal.com's latency tail ─────────────────────────────────────────────────

def test_a_timed_out_read_is_retried_once(monkeypatch):
    """Measured live: /v2/bookings answers in ~0.4s median, and one call in
    four blew past the 6s budget. That tail told a caller "I couldn't retrieve
    your booking" for something that works most of the time."""
    import httpx
    calls = {"n": 0}

    class _Client:
        def __init__(self, timeout=None): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False

        def get(self, url, params=None, headers=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise httpx.ReadTimeout("too slow")
            return _Resp(200, {"data": [{"uid": "abc", "status": "accepted",
                                         "start": "2026-08-10T09:00:00Z"}]})

    monkeypatch.setattr(httpx, "Client", _Client, raising=False)
    rows = cal._upcoming(CONN, {"attendeeEmail": "a@b.com"})
    assert calls["n"] == 2, "it gave up on a transient stall"
    assert rows and rows[0]["uid"] == "abc"


def test_it_retries_only_once(monkeypatch):
    """Unbounded retries would hold a caller far past any useful budget."""
    import httpx
    calls = {"n": 0}

    class _Client:
        def __init__(self, timeout=None): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False

        def get(self, url, params=None, headers=None):
            calls["n"] += 1
            raise httpx.ReadTimeout("still slow")

    monkeypatch.setattr(httpx, "Client", _Client, raising=False)
    assert cal._upcoming(CONN, {"attendeeEmail": "a@b.com"}) is None
    assert calls["n"] == 2


def test_an_http_error_is_not_retried(monkeypatch):
    """A 4xx is an ANSWER. Repeating it just doubles the wait before saying the
    same thing."""
    import httpx
    calls = {"n": 0}

    class _Client:
        def __init__(self, timeout=None): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False

        def get(self, url, params=None, headers=None):
            calls["n"] += 1
            return _Resp(404, {"error": "nope"}, text="nope")

    monkeypatch.setattr(httpx, "Client", _Client, raising=False)
    assert cal._upcoming(CONN, {"attendeeEmail": "a@b.com"}) is None
    assert calls["n"] == 1


def test_writes_are_never_retried():
    """A repeated booking POST could create the appointment twice. The retry
    helper is GET-only, and book/reschedule/cancel must not reach it."""
    import inspect
    src = inspect.getsource(cal)
    helper = src[src.index("def _get_with_one_retry"):]
    helper = helper[:helper.index("\ndef ", 1)]
    assert "client.post" not in helper
    for fn in (cal.book_appointment, cal.reschedule_appointment, cal.cancel_appointment):
        assert "_get_with_one_retry" not in inspect.getsource(fn), fn.__name__


def test_it_forbids_claiming_the_confirmation_bounced(posts):
    """Live smoke test: asked "why didn't I get an email confirmation?", the
    assistant answered "We sent the confirmation... which likely bounced back."
    Nothing was ever sent — Cal.com refused the address, so we booked under the
    placeholder. That answer sends someone hunting a spam folder for an email
    that does not exist."""
    posts["queue"] = [_BAD, _OK]
    out = cal.book_appointment(_ARGS, CTX, CONN)
    assert "was sent and none is coming" in out
    assert "never say a confirmation was sent" in out.lower()
    assert "spam" in out.lower()
