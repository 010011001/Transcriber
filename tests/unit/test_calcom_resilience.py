"""Booking must survive a slow provider, because Pro customers depend on it.

On 2026-08-07 two 6s availability reads landed inside one Cal.com slowdown and
a booking ended there. Cal.com is not generally slow — measured over 14 live
calls: median 0.89s, p90 2.6s, max 3.9s — but "usually fast" is not a
guarantee, and asking live every single time makes every conversation depend on
one third-party call finishing in seconds.

The load-bearing idea: book_appointment is the AUTHORITY and already reports a
taken slot honestly, so an availability read may be slightly out of date. Reads
can be cached and served stale; writes never are.
"""
from datetime import datetime, timedelta, timezone

import fakeredis
import pytest

import app.services.voice_tools.providers.calcom as cal
from app.config import settings


CONN = {"secrets": {"api_key": "k"}, "config": {"event_type_id": 42}}
START = datetime(2026, 8, 10, 9, 0, tzinfo=timezone.utc)
END = START + timedelta(hours=8)


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr("app.services.redis_service.get_redis_client", lambda: r)
    return r


class _Resp:
    def __init__(self, status=200, payload=None):
        self.status_code = status
        self._payload = payload
        self.text = str(payload or "")

    def json(self):
        return self._payload


def _slots_payload(*hours):
    return {"data": {"slots": {"2026-08-10": [
        {"time": f"2026-08-10T{h:02d}:00:00Z"} for h in hours]}}}


@pytest.fixture
def calls(monkeypatch):
    state = {"n": 0, "raise": None, "payload": _slots_payload(9, 10)}

    def fake_get(url, params, headers, timeout):
        state["n"] += 1
        if state["raise"]:
            raise state["raise"]
        return _Resp(200, state["payload"])

    monkeypatch.setattr(cal, "_get_with_one_retry", fake_get)
    return state


# ── the read is not repeated needlessly ────────────────────────────────────

def test_a_repeated_question_does_not_ask_again(calls):
    """Callers rephrase. Asking Cal.com every time is latency and one more
    chance to hit a slow moment."""
    first = cal._get_slots(CONN, START, END)
    second = cal._get_slots(CONN, START, END)
    assert first == second
    assert calls["n"] == 1


def test_a_different_window_is_its_own_question(calls):
    cal._get_slots(CONN, START, END)
    cal._get_slots(CONN, START + timedelta(days=1), END + timedelta(days=1))
    assert calls["n"] == 2


# ── and it survives the provider failing ───────────────────────────────────

def test_a_timeout_serves_the_last_good_answer(calls):
    """The failure that ended a real booking. One slow moment must not cost
    the conversation."""
    good = cal._get_slots(CONN, START, END)
    assert good

    calls["raise"] = RuntimeError("read timed out")
    # Past the fresh window, so it genuinely tries Cal.com and falls back.
    from app.services import redis_service
    import json
    key = cal._slots_cache_key(42, START, END)
    raw = json.loads(redis_service.get_redis_client().get(key))
    raw["ts"] = raw["ts"] - (settings.CALCOM_SLOTS_FRESH_SEC + 5)
    redis_service.get_redis_client().set(key, json.dumps(raw))

    served = cal._get_slots(CONN, START, END)
    assert served == good, "told the caller we could not check, with an answer in hand"


def test_a_stale_answer_eventually_expires(calls, monkeypatch):
    """Serving hours-old availability would start inventing free slots."""
    cal._get_slots(CONN, START, END)
    import json
    from app.services import redis_service
    key = cal._slots_cache_key(42, START, END)
    raw = json.loads(redis_service.get_redis_client().get(key))
    raw["ts"] = raw["ts"] - (settings.CALCOM_SLOTS_STALE_SEC + 60)
    redis_service.get_redis_client().set(key, json.dumps(raw))

    calls["raise"] = RuntimeError("read timed out")
    assert cal._get_slots(CONN, START, END) is None


def test_an_http_error_is_not_papered_over(calls, monkeypatch):
    """A 4xx is an ANSWER — a wrong event type, a revoked key. Serving cache
    over it would hide a broken connection behind stale data."""
    cal._get_slots(CONN, START, END)

    def erroring(url, params, headers, timeout):
        return _Resp(404, {"error": "not found"})
    monkeypatch.setattr(cal, "_get_with_one_retry", erroring)

    import json
    from app.services import redis_service
    key = cal._slots_cache_key(42, START, END)
    raw = json.loads(redis_service.get_redis_client().get(key))
    raw["ts"] = raw["ts"] - (settings.CALCOM_SLOTS_FRESH_SEC + 5)
    redis_service.get_redis_client().set(key, json.dumps(raw))

    assert cal._get_slots(CONN, START, END) is None


def test_no_cache_and_a_timeout_still_fails_honestly(calls):
    calls["raise"] = RuntimeError("read timed out")
    assert cal._get_slots(CONN, START, END) is None


# ── the budget ─────────────────────────────────────────────────────────────

def test_the_read_budget_covers_the_measured_tail():
    """p90 was 2.6s and the worst of 14 was 3.9s. 6s left no room."""
    assert settings.CALCOM_READ_TIMEOUT_SEC >= 8


def test_writes_are_never_served_from_cache():
    """A booking must reflect reality at the moment it is made."""
    import inspect
    src = inspect.getsource(cal.book_appointment)
    assert "_read_slots_cache" not in src
    assert "_slots_cache_key" not in src
