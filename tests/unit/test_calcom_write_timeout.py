"""A write that times out must not be reported as a failure without checking.

Observed on a live test 2026-08-05: the Cal.com booking POST exceeded the 6s
VOICE_TOOL_TIMEOUT_SEC, our client gave up, the caller was told "nothing was
booked" — and Cal.com had created the appointment anyway. That ghost booking is
the worst outcome available: the caller rebooks or walks away, and the owner is
left holding a phantom slot they will never be paid for.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.services.voice_tools.providers import calcom


class _Ctx:
    user_id = "u1"
    timezone = "Asia/Manila"
    channel = "chat"
    surface = "app"


CONN = {"secrets": {"api_key": "k"}, "config": {"event_type_id": "1"}}
WHEN = (datetime.now(timezone.utc) + timedelta(days=7)).replace(microsecond=0)
WHEN_ISO = WHEN.strftime("%Y-%m-%dT%H:%M:%SZ")


def _client(monkeypatch, *, post_raises=True, existing=None):
    """POST blows up (a timeout); GET returns `existing` bookings."""
    class _R:
        status_code = 200
        text = ""
        def __init__(self, payload):
            self._p = payload
        def json(self):
            return self._p

    class _Client:
        def __init__(self, *a, **kw):
            self.timeout = kw.get("timeout")
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def post(self, *a, **kw):
            if post_raises:
                raise RuntimeError("The read operation timed out")
            return _R({})
        def get(self, *a, **kw):
            return _R({"data": existing or []})

    import httpx
    monkeypatch.setattr(httpx, "Client", _Client)


def test_writes_get_a_longer_budget_than_reads():
    from app.config import settings
    assert calcom.WRITE_TIMEOUT_SEC > settings.VOICE_TOOL_TIMEOUT_SEC


def test_a_timeout_that_actually_LANDED_is_reported_as_booked(monkeypatch):
    """The exact ghost-booking case."""
    landed = [{
        "uid": "abc", "status": "accepted", "start": WHEN.isoformat(),
        "attendees": [{"email": "ana@example.com"}],
    }]
    _client(monkeypatch, post_raises=True, existing=landed)

    out = calcom.book_appointment(
        {"startDateTime": WHEN_ISO, "name": "Ana", "email": "ana@example.com"},
        _Ctx(), CONN)
    assert "BOOKED" in out, f"ghost booking reported as a failure: {out}"


def test_a_timeout_that_did_NOT_land_still_says_nothing_was_booked(monkeypatch):
    """Don't invent a success either — the caller would turn up to nothing."""
    _client(monkeypatch, post_raises=True, existing=[])
    out = calcom.book_appointment(
        {"startDateTime": WHEN_ISO, "name": "Ana", "email": "ana@example.com"},
        _Ctx(), CONN)
    assert "UNAVAILABLE" in out and "nothing was booked" in out


def test_a_booking_at_a_DIFFERENT_time_is_not_mistaken_for_ours(monkeypatch):
    """Someone's unrelated appointment must not be read as confirmation."""
    other = [{
        "uid": "zzz", "status": "accepted",
        "start": (WHEN + timedelta(hours=3)).isoformat(),
        "attendees": [{"email": "ana@example.com"}],
    }]
    _client(monkeypatch, post_raises=True, existing=other)
    out = calcom.book_appointment(
        {"startDateTime": WHEN_ISO, "name": "Ana", "email": "ana@example.com"},
        _Ctx(), CONN)
    assert "UNAVAILABLE" in out


def test_a_cancelled_booking_does_not_count_as_landed(monkeypatch):
    cancelled = [{
        "uid": "abc", "status": "cancelled", "start": WHEN.isoformat(),
        "attendees": [{"email": "ana@example.com"}],
    }]
    _client(monkeypatch, post_raises=True, existing=cancelled)
    out = calcom.book_appointment(
        {"startDateTime": WHEN_ISO, "name": "Ana", "email": "ana@example.com"},
        _Ctx(), CONN)
    assert "UNAVAILABLE" in out


def test_phone_only_booking_is_verified_by_phone(monkeypatch):
    landed = [{
        "uid": "abc", "status": "accepted", "start": WHEN.isoformat(),
        "attendees": [{"phoneNumber": "+63 917 000 1234"}],
    }]
    _client(monkeypatch, post_raises=True, existing=landed)
    out = calcom.book_appointment(
        {"startDateTime": WHEN_ISO, "name": "Ana", "phone": "09170001234"},
        _Ctx(), CONN)
    assert "BOOKED" in out
