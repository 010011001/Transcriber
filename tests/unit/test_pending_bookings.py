"""Holding a booking when the calendar provider is unreachable.

Cal.com goes down and the conversation used to end there: "I couldn't check the
schedule", and the caller walks. This holds the slot, tells them the
confirmation is following, and delivers it when the provider returns.

The promise is the hard part, not the queue. Telling someone they are booked
and then failing to deliver is worse than telling them to call back — so a
booking is only held on POSITIVE evidence the slot was free, a held slot counts
as taken for everyone else, and an undeliverable one reaches a human with the
caller's details rather than being dropped.
"""
from datetime import datetime, timedelta, timezone

import pytest

import app.services.voice_tools.providers.calcom as cal
from app.services.voice_tools.base import ToolContext


CTX = ToolContext(user_id="owner-1", timezone="Europe/London",
                  channel="voice", surface="widget")
CONN = {"secrets": {"api_key": "k"}, "config": {"event_type_id": 42}}
WHEN = datetime(2026, 8, 12, 9, 0, tzinfo=timezone.utc)
WHEN_ISO = "2026-08-12T10:00:00+01:00"      # 09:00Z, in the business zone

ARGS = {"startDateTime": WHEN_ISO, "name": "Ada Lovelace",
        "email": "ada@example.com", "phone": "555-0100"}


@pytest.fixture
def provider_down(monkeypatch):
    """Cal.com refuses every call, as in a real outage."""
    import httpx

    class _Dead:
        def __init__(self, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, *a, **kw):
            raise httpx.ReadTimeout("provider down")

        def get(self, *a, **kw):
            raise httpx.ReadTimeout("provider down")

    def dead_get(*a, **k):
        raise httpx.ReadTimeout("provider down")

    monkeypatch.setattr(httpx, "Client", _Dead, raising=False)
    monkeypatch.setattr(cal, "_get_with_one_retry", dead_get)


@pytest.fixture
def saw_it_free(monkeypatch):
    """We have a cached read showing the slot was available."""
    monkeypatch.setattr(cal, "_read_slots_cache", lambda key: ([WHEN], 30.0))


@pytest.fixture
def never_saw_it(monkeypatch):
    monkeypatch.setattr(cal, "_read_slots_cache", lambda key: (None, None))


@pytest.fixture
def queue(monkeypatch):
    """An in-memory stand-in carrying the real unique-slot behaviour."""
    held = {}

    # Mirrors the real signature deliberately. A fake that quietly absorbs
    # kwargs is how `service` went missing on the way into the queue without a
    # single test noticing.
    def hold(user_id, event_type_id, start_at, name, email="", phone="",
             notes="", timezone_name="UTC", duration_min=None, service=""):
        key = (event_type_id, start_at.replace(microsecond=0))
        if key in held:
            return None                      # what the unique index does
        held[key] = {"id": "row%d" % len(held), "attendee_name": name}
        return held[key]

    import app.services.pending_bookings as pb
    monkeypatch.setattr(pb, "hold", hold)
    monkeypatch.setattr(pb, "held_slots",
                        lambda et, s, e: [k[1] for k in held if k[0] == et])
    return held


# ── the booking is kept, not lost ──────────────────────────────────────────

def test_an_outage_holds_the_booking(provider_down, saw_it_free, queue):
    out = cal.book_appointment(ARGS, CTX, CONN)
    assert "HELD" in out
    assert len(queue) == 1


def test_the_caller_is_told_the_truth(provider_down, saw_it_free, queue):
    """Not "you are booked" — we cannot confirm it. Not "we failed" — we did
    not. The slot is theirs and the confirmation is following."""
    out = cal.book_appointment(ARGS, CTX, CONN).lower()
    assert "reserved" in out or "held" in out
    assert "confirm" in out
    assert "do not offer to take a message" in out


def test_it_refuses_to_promise_blind(provider_down, never_saw_it, queue):
    """With no evidence the slot was free, holding it is a promise made blind —
    and someone arriving for an appointment that was never made is worse off
    than someone asked to phone."""
    out = cal.book_appointment(ARGS, CTX, CONN)
    assert "UNAVAILABLE" in out
    assert len(queue) == 0


# ── and it cannot be double-booked ─────────────────────────────────────────

def test_a_second_caller_cannot_take_the_same_slot(provider_down, saw_it_free, queue):
    first = cal.book_appointment(ARGS, CTX, CONN)
    second = cal.book_appointment(dict(ARGS, name="Grace Hopper"), CTX, CONN)
    assert "HELD" in first
    assert "JUST TAKEN" in second
    assert len(queue) == 1


def test_a_held_slot_is_not_offered_to_anyone_else(monkeypatch):
    """Cal.com does not know about a held booking, so this is the only place
    that can stop it being offered again."""
    import app.services.pending_bookings as pb
    monkeypatch.setattr(pb, "held_slots", lambda et, s, e: [WHEN])
    later = WHEN + timedelta(minutes=30)
    remaining = cal._without_held_slots(
        42, [WHEN, later], WHEN - timedelta(hours=8), WHEN + timedelta(hours=8))
    assert remaining == [later]


def test_an_unreadable_queue_fails_open(monkeypatch):
    """Failing closed would hide real availability from every caller because
    one table was briefly unreadable. Failing open risks a double booking that
    Cal.com itself then refuses honestly."""
    import app.services.pending_bookings as pb

    def boom(*a, **k):
        raise RuntimeError("database down")

    monkeypatch.setattr(pb, "held_slots", boom)
    slots = [WHEN, WHEN + timedelta(minutes=30)]
    assert cal._without_held_slots(42, slots, WHEN, WHEN) == slots


# ── delivering it ──────────────────────────────────────────────────────────

def test_delivery_uses_the_real_booking_path():
    """A second code path would drift from the real one and only ever run
    during an outage — the worst time to discover it had."""
    import inspect
    from app.services import pending_booking_flush as f
    assert "calcom.book_appointment" in inspect.getsource(f._deliver_one)


def test_a_delivered_booking_leaves_the_queue(monkeypatch):
    from app.services import pending_booking_flush as f
    import app.services.pending_bookings as pb

    cleared = []
    monkeypatch.setattr(pb, "due", lambda limit=25: [{"id": "r1", "attempts": 0}])
    monkeypatch.setattr(pb, "delivered", lambda rid: cleared.append(rid))
    monkeypatch.setattr(f, "_deliver_one", lambda row: True)

    assert f.flush()["delivered"] == 1
    assert cleared == ["r1"]


def test_a_failure_is_recorded_not_dropped(monkeypatch):
    from app.services import pending_booking_flush as f
    import app.services.pending_bookings as pb

    noted = []
    monkeypatch.setattr(pb, "due", lambda limit=25: [{"id": "r1", "attempts": 2}])
    monkeypatch.setattr(pb, "note_failure",
                        lambda rid, n, err: noted.append((rid, n, err)))

    def fails(row):
        raise RuntimeError("still down")

    monkeypatch.setattr(f, "_deliver_one", fails)
    assert f.flush()["failed"] == 1
    assert noted[0][0] == "r1"


def test_one_bad_booking_does_not_block_the_rest(monkeypatch):
    from app.services import pending_booking_flush as f
    import app.services.pending_bookings as pb

    monkeypatch.setattr(pb, "due", lambda limit=25: [
        {"id": "bad", "attempts": 0}, {"id": "good", "attempts": 0}])
    monkeypatch.setattr(pb, "note_failure", lambda *a: None)
    delivered = []
    monkeypatch.setattr(pb, "delivered", lambda rid: delivered.append(rid))

    def one_fails(row):
        if row["id"] == "bad":
            raise RuntimeError("nope")
        return True

    monkeypatch.setattr(f, "_deliver_one", one_fails)
    out = f.flush()
    assert out == {"considered": 2, "delivered": 1, "failed": 1}
    assert delivered == ["good"]


def test_it_gives_up_eventually_and_asks_for_a_human():
    from app.services import pending_bookings as pb
    assert pb.MAX_ATTEMPTS >= 5, "gives up before an ordinary outage ends"
    assert pb.MAX_ATTEMPTS <= 30, "retries so long nobody is ever told"


def test_everything_the_owner_requires_survives_the_queue(provider_down, saw_it_free, monkeypatch):
    """Found by an outage drill, not by these tests — they mocked the queue, so
    nothing replayed a stored row through the real booking path.

    `service` was folded into the notes column when held, so the replay arrived
    without it and this owner's require_service refused it. The caller had
    already been told their slot was reserved.
    """
    captured = {}

    def hold(**kw):
        captured.update(kw)
        return {"id": "r1"}

    import app.services.pending_bookings as pb
    monkeypatch.setattr(pb, "hold", hold)
    cal.book_appointment(dict(ARGS, service="cleaning", notes="back pain"),
                         CTX, CONN)

    assert captured.get("service") == "cleaning", "service was lost on the way in"
    assert captured.get("notes") == "back pain", "notes and service were conflated"


def test_delivery_replays_every_required_field(monkeypatch):
    from app.services import pending_booking_flush as f

    sent = {}

    def fake_book(args, ctx, conn):
        sent.update(args)
        return "BOOKED — confirmed"

    monkeypatch.setattr("app.services.voice_tools.providers.calcom.book_appointment",
                        fake_book)
    monkeypatch.setattr("app.services.connection_service.get_connection",
                        lambda u, p: {"secrets": {"api_key": "k"},
                                      "config": {"event_type_id": 42}})

    assert f._deliver_one({
        "id": "r1", "user_id": "owner-1", "start_at": "2026-08-12T09:00:00+00:00",
        "attendee_name": "Ada", "attendee_email": "a@b.com",
        "attendee_phone": "555", "notes": "back pain", "service": "cleaning",
        "timezone": "Europe/London",
    }) is True

    for field in ("name", "email", "phone", "service", "notes"):
        assert sent.get(field), f"{field} did not survive the queue"
