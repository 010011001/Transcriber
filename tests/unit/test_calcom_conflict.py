"""A taken slot must read as "just taken", not as an outage.

Verified against the live Cal.com API 2026-08-04: booking a slot that is
already taken returns HTTP **400**, not 409, with the reason in the body:

    {"error":{"message":"User either already has booking at this time or is
     not available"}}

Matching on the status alone sent a perfectly recoverable conflict down the
generic path, so the assistant offered to "take their details so someone can
confirm" instead of simply proposing another time. That matters because
/v2/slots lags a fresh booking by up to a minute — also measured — so the
caller was told the slot was free seconds earlier. The conflict is the EXPECTED
outcome of that race, not a failure.
"""
import pytest

from app.services.voice_tools.providers import calcom


@pytest.mark.parametrize("body", [
    '{"error":{"message":"User either already has booking at this time or is not available"}}',
    '{"error":{"message":"no_available_users_found_error"}}',
    '{"message":"Slot not available"}',
    '{"message":"That time is already booked"}',
])
def test_conflict_bodies_are_recognised(body):
    assert calcom._is_slot_conflict(body) is True


@pytest.mark.parametrize("body", [
    '{"error":{"message":"Invalid API key"}}',
    '{"error":{"message":"eventTypeId is required"}}',
    '{"error":{"message":"Internal server error"}}',
    "",
])
def test_real_failures_are_not_mistaken_for_conflicts(body):
    """Calling a broken integration 'just taken' would hide an outage behind a
    plausible-sounding excuse, and the owner would never hear about it."""
    assert calcom._is_slot_conflict(body) is False


def _book_with(monkeypatch, status, body):
    class _Resp:
        status_code = status
        text = body

    class _Client:
        def __init__(self, *a, **kw):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def post(self, *a, **kw):
            return _Resp()

    # book_appointment imports httpx INSIDE the function, so patch the module.
    import httpx
    monkeypatch.setattr(httpx, "Client", _Client)

    conn = {"secrets": {"api_key": "k"}, "config": {"event_type_id": "1"}}

    class _Ctx:
        user_id = "u1"
        timezone = "Asia/Manila"
        channel = "chat"
        surface = "app"

    # A contact detail is required before the request is even attempted, so
    # these cases — which are about the RESPONSE — have to supply one.
    return calcom.book_appointment(
        {"startDateTime": "2026-08-12T08:00:00Z", "name": "Test",
         "email": "test@example.com"}, _Ctx(), conn)


def test_a_400_conflict_tells_the_assistant_to_offer_another_time(monkeypatch):
    out = _book_with(
        monkeypatch, 400,
        '{"error":{"message":"User either already has booking at this time or is not available"}}')
    assert "JUST TAKEN" in out
    assert "another time" in out.lower()
    assert "take their details" not in out.lower()


def test_a_409_still_works(monkeypatch):
    out = _book_with(monkeypatch, 409, '{"message":"conflict"}')
    assert "JUST TAKEN" in out


def test_a_genuine_error_still_takes_a_message(monkeypatch):
    out = _book_with(monkeypatch, 400, '{"error":{"message":"Invalid API key"}}')
    assert "COULD NOT BOOK" in out
    assert "take their details" in out.lower()
