"""Cal.com booking backend + provider dispatch.

Cal.com's cal-api-version has moved between releases and its response shapes
vary, so the parser is deliberately permissive. These tests pin that
permissiveness: a shape change must not break a live conversation.
"""
from datetime import datetime, timedelta, timezone

import pytest

import app.services.voice_tools.providers.calcom as cal
from app.services.voice_tools.base import ToolContext

CTX = ToolContext(user_id="owner-1", timezone="Asia/Manila", channel="chat", surface="widget")
CONN = {
    "secrets": {"api_key": "cal_live_x"},
    "config": {"event_type_id": 123},
}

WHEN = datetime(2026, 7, 29, 6, 0, tzinfo=timezone.utc)   # 2 PM Manila
WHEN_ISO = "2026-07-29T14:00:00+08:00"


class _Resp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self._payload = payload
        self.text = text or (str(payload) if payload else "")

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


@pytest.fixture
def http(monkeypatch):
    state = {"payload": None, "status": 200, "sent": {}, "raise": None}

    class _Client:
        def __init__(self, timeout=None):
            state["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, params=None, headers=None):
            state["sent"] = {"url": url, "params": params, "headers": headers}
            if state["raise"]:
                raise state["raise"]
            return _Resp(state["status"], state["payload"])

        def post(self, url, json=None, headers=None):
            state["sent"] = {"url": url, "json": json, "headers": headers}
            if state["raise"]:
                raise state["raise"]
            return _Resp(state["status"], state["payload"], text="err")

    import httpx
    monkeypatch.setattr(httpx, "Client", _Client, raising=False)
    return state


def _slots(*times):
    return {"status": "success", "data": {"slots": {
        "2026-07-29": [{"time": t} for t in times]
    }}}


# â”€â”€ Slot parsing tolerates their shape churn â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@pytest.mark.parametrize("payload", [
    {"data": {"slots": {"2026-07-29": [{"time": "2026-07-29T06:00:00Z"}]}}},
    {"data": {"2026-07-29": [{"start": "2026-07-29T06:00:00Z"}]}},
    {"data": {"slots": [{"time": "2026-07-29T06:00:00Z"}]}},
    {"slots": ["2026-07-29T06:00:00Z"]},
])
def test_parses_every_slot_shape_seen(payload):
    parsed = cal._parse_slots(payload)
    assert parsed and parsed[0] == WHEN


def test_parse_ignores_junk_without_raising():
    assert cal._parse_slots({"data": {"slots": [{"nope": 1}, "not-a-date"]}}) == []


# â”€â”€ check_availability â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_free_when_the_requested_slot_is_bookable(http):
    http["payload"] = _slots("2026-07-29T06:00:00Z")
    out = cal.check_availability({"startDateTime": WHEN_ISO, "timeZone": "Asia/Manila"}, CTX, CONN)
    assert out.startswith("FREE")
    assert "2:00 PM" in out


def test_busy_offers_the_nearest_alternatives(http):
    """A bare 'no' leaves the assistant with nothing to say next â€” the
    alternatives are what turn a refusal into a booking."""
    http["payload"] = _slots("2026-07-29T07:00:00Z", "2026-07-29T08:30:00Z")
    out = cal.check_availability({"startDateTime": WHEN_ISO, "timeZone": "Asia/Manila"}, CTX, CONN)
    assert out.startswith("BUSY")
    assert "3:00 PM" in out and "4:30 PM" in out


def test_busy_with_nothing_nearby_says_try_another_day(http):
    http["payload"] = {"data": {"slots": {}}}
    out = cal.check_availability({"startDateTime": WHEN_ISO}, CTX, CONN)
    assert out.startswith("BUSY")
    assert "different day" in out


def test_unreadable_time_asks_the_person_again(http):
    out = cal.check_availability({"startDateTime": "sometime tuesday"}, CTX, CONN)
    assert "COULD NOT READ THE TIME" in out
    assert http["sent"] == {}          # never called Cal.com


def test_api_failure_stays_speakable(http):
    http["raise"] = RuntimeError("boom")
    out = cal.check_availability({"startDateTime": WHEN_ISO}, CTX, CONN)
    assert "UNAVAILABLE" in out
    assert "take their details" in out


def test_http_error_stays_speakable(http):
    http["status"] = 500
    out = cal.check_availability({"startDateTime": WHEN_ISO}, CTX, CONN)
    assert "UNAVAILABLE" in out


def test_uses_the_calendar_read_budget(http):
    """A calendar read has its own budget, separate from the generic 6s
    interactive one. The assistant SAYS "let me check the calendar" while it
    waits, so the caller is not in silence and a slow answer beats no answer —
    two 6s attempts both timing out is what ended a live booking on
    2026-08-07."""
    from app.config import settings
    http["payload"] = _slots("2026-07-29T06:00:00Z")
    cal.check_availability({"startDateTime": WHEN_ISO}, CTX, CONN)
    assert http["timeout"] == settings.CALCOM_READ_TIMEOUT_SEC
    assert settings.CALCOM_READ_TIMEOUT_SEC > settings.VOICE_TOOL_TIMEOUT_SEC


def test_slots_request_carries_the_configurable_api_version(http):
    http["payload"] = _slots("2026-07-29T06:00:00Z")
    conn = {**CONN, "config": {**CONN["config"], "slots_api_version": "2099-01-01"}}
    cal.check_availability({"startDateTime": WHEN_ISO}, CTX, conn)
    assert http["sent"]["headers"]["cal-api-version"] == "2099-01-01"
    assert http["sent"]["params"]["eventTypeId"] == "123"


# â”€â”€ book_appointment â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_booking_sends_utc_and_a_nested_attendee(http):
    """Cal.com wants the start in UTC and name/email/timeZone nested under
    `attendee` â€” flat fields are rejected."""
    http["payload"] = {"status": "success", "data": {"uid": "abc"}}
    out = cal.book_appointment(
        {"startDateTime": WHEN_ISO, "name": "Maria", "email": "m@example.com",
         "timeZone": "Asia/Manila", "phone": "+639170000000"},
        CTX, CONN,
    )
    body = http["sent"]["json"]
    assert body["start"] == "2026-07-29T06:00:00Z"
    assert body["eventTypeId"] == 123
    assert body["attendee"] == {
        "name": "Maria", "email": "m@example.com",
        "timeZone": "Asia/Manila", "phoneNumber": "+639170000000",
    }
    assert out.startswith("BOOKED")
    assert "Maria" in out


def test_booking_requires_a_name(http):
    out = cal.book_appointment({"startDateTime": WHEN_ISO}, CTX, CONN)
    assert "NEED A NAME" in out
    assert http["sent"] == {}


def test_conflict_is_reported_honestly(http):
    """Never claim a booking that does not exist."""
    http["status"] = 409
    out = cal.book_appointment({"startDateTime": WHEN_ISO, "name": "Maria", "email": "maria@example.com"}, CTX, CONN)
    assert "JUST TAKEN" in out


def test_rejected_booking_says_nothing_was_booked(http):
    http["status"] = 400
    out = cal.book_appointment({"startDateTime": WHEN_ISO, "name": "Maria", "email": "maria@example.com"}, CTX, CONN)
    assert "COULD NOT BOOK" in out
    assert "nothing was booked" in out


def test_network_failure_says_nothing_was_booked(http):
    http["raise"] = RuntimeError("timeout")
    out = cal.book_appointment({"startDateTime": WHEN_ISO, "name": "Maria", "email": "maria@example.com"}, CTX, CONN)
    assert "nothing was booked" in out


# â”€â”€ Provider dispatch â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_calcom_wins_when_both_are_connected(monkeypatch):
    """Cal.com knows business hours and buffers; the webhook is the escape
    hatch. Offering the model two ways to do one thing invites bad picks."""
    from app.services.voice_tools.providers import booking
    import app.services.connection_service as cs

    monkeypatch.setattr(
        cs, "get_connection",
        lambda u, p: {"provider": p, "secrets": {}, "config": {}}, raising=False,
    )
    provider, _ = booking._active_provider("u1")
    assert provider == "calcom"


def test_falls_through_to_webhook_when_calcom_absent(monkeypatch):
    from app.services.voice_tools.providers import booking
    import app.services.connection_service as cs

    monkeypatch.setattr(
        cs, "get_connection",
        lambda u, p: None if p == "calcom" else {"provider": p, "secrets": {}, "config": {}},
        raising=False,
    )
    provider, _ = booking._active_provider("u1")
    assert provider == "webhook"


def test_no_provider_tells_the_assistant_to_take_details(monkeypatch):
    from app.services.voice_tools.providers import booking
    import app.services.connection_service as cs
    monkeypatch.setattr(cs, "get_connection", lambda u, p: None, raising=False)
    out = booking._dispatch("check_availability", {}, CTX)
    assert "NOT CONNECTED" in out


def test_webhook_tool_toggle_is_still_honoured(monkeypatch):
    """The owner unticked it â€” dispatch must not route around that."""
    from app.services.voice_tools.providers import booking
    import app.services.connection_service as cs
    monkeypatch.setattr(
        cs, "get_connection",
        lambda u, p: None if p == "calcom" else {
            "provider": "webhook", "secrets": {"url": "https://x"},
            "config": {"tools": ["check_availability"]},
        },
        raising=False,
    )
    out = booking._dispatch("book_appointment", {}, CTX)
    assert "UNAVAILABLE" in out


def test_booking_tools_hidden_until_something_is_connected(monkeypatch):
    from app.services.voice_tools import registry
    from app.services.voice_tools.providers.booking import register_booking_tools

    monkeypatch.setattr(registry, "_REGISTRY", {}, raising=False)
    register_booking_tools()

    import app.services.connection_service as cs
    monkeypatch.setattr(cs, "has_connection", lambda u, p: False, raising=False)
    assert registry.get_tool_specs(CTX) == []

    monkeypatch.setattr(cs, "has_connection", lambda u, p: p == "calcom", raising=False)
    assert {s.name for s in registry.get_tool_specs(CTX)} == {
        "check_availability", "book_appointment",
        "find_booking", "reschedule_appointment", "cancel_appointment",
    }


# â”€â”€ Credential verification â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_bad_key_is_rejected_at_setup_not_mid_conversation(http):
    http["status"] = 401
    ok, message = cal.verify_credentials("cal_live_wrong")
    assert ok is False
    assert "rejected" in message.lower()


def test_good_key_returns_a_label(http):
    http["payload"] = {"data": {"email": "maria@clinic.example"}}
    ok, label = cal.verify_credentials("cal_live_ok")
    assert ok is True and label == "maria@clinic.example"
