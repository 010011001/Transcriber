"""A calendar connection that says `active` while failing every lookup.

The connection row goes green the moment the API KEY verifies, and it never
says anything else afterwards. So a deleted event type or a rotated key breaks
booking completely while the dashboard still looks healthy — the assistant
tells visitors it can't check the calendar, and the owner only finds out if
someone complains.
"""
import json
import time

import fakeredis
import pytest

from hermes.sentry import checks as C


class _Resp:
    def __init__(self, status):
        self.status_code = status


@pytest.fixture
def probe_env(monkeypatch):
    """One Cal.com connection, and control over what Cal.com answers."""
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(C, "sentry_redis", lambda: r)

    state = {"status": 200, "calls": 0, "rows": [{"user_id": "owner-aaaaaaaa"}]}

    class _Table:
        def select(self, *a): return self
        def eq(self, *a): return self
        def limit(self, *a): return self
        def execute(self): return type("R", (), {"data": state["rows"]})()

    monkeypatch.setattr(C, "get_supabase_client",
                        lambda: type("C", (), {"from_": lambda s, t: _Table()})())

    import app.services.connection_service as cs
    monkeypatch.setattr(cs, "get_connection", lambda u, p: {
        "secrets": {"api_key": "cal_live_x"},
        "config": {"event_type_id": 2193571},
    })

    def _get(url, **kw):
        state["calls"] += 1
        return _Resp(state["status"])

    monkeypatch.setattr(C.httpx, "get", _get)
    return state, r


def test_a_deleted_event_type_is_reported(probe_env):
    state, _ = probe_env
    state["status"] = 404
    inc = C._booking_connections()
    assert inc is not None
    assert "2193571" in inc.detail
    assert inc.severity == "high"


def test_a_revoked_key_is_reported(probe_env):
    state, _ = probe_env
    state["status"] = 401
    inc = C._booking_connections()
    assert inc and "key" in inc.detail.lower()


def test_a_working_calendar_is_quiet(probe_env):
    state, _ = probe_env
    state["status"] = 200
    assert C._booking_connections() is None


def test_a_transient_failure_does_not_page(probe_env, monkeypatch):
    """A 500 or a blip self-heals; only permanent breakage is actionable."""
    state, _ = probe_env
    state["status"] = 503
    assert C._booking_connections() is None


def test_a_network_error_does_not_page(probe_env, monkeypatch):
    _, _ = probe_env

    def _boom(url, **kw):
        raise RuntimeError("connection reset")
    monkeypatch.setattr(C.httpx, "get", _boom)
    assert C._booking_connections() is None


# ── The probe is throttled, the verdict is not ─────────────────────────────

def test_it_does_not_call_calcom_every_sweep(probe_env):
    """Sweeps run every 2 minutes. Probing each time would mean thousands of
    outbound calls a day for an answer that changes rarely."""
    state, _ = probe_env
    state["status"] = 404
    C._booking_connections()
    calls_after_first = state["calls"]
    for _ in range(5):
        C._booking_connections()
    assert state["calls"] == calls_after_first


def test_the_alert_survives_between_probes(probe_env):
    """If the cached verdict were dropped, the incident would resolve and
    re-fire every sweep — Hermes would cry wolf all day."""
    state, _ = probe_env
    state["status"] = 404
    assert C._booking_connections() is not None
    state["status"] = 200          # would look healthy if it re-probed
    assert C._booking_connections() is not None, "verdict was not cached"


def test_a_stale_verdict_gets_re_probed(probe_env):
    state, r = probe_env
    state["status"] = 404
    assert C._booking_connections() is not None

    aged = json.loads(r.get(C._BOOKING_PROBE_KEY))
    aged["ts"] = time.time() - (C._BOOKING_PROBE_EVERY_S + 60)
    r.set(C._BOOKING_PROBE_KEY, json.dumps(aged))

    state["status"] = 200
    assert C._booking_connections() is None, "a fixed connection stayed broken"


# ── What must NOT be probed ────────────────────────────────────────────────

def test_only_calcom_connections_are_selected(probe_env, monkeypatch):
    """A `webhook` connection points at the customer's own automation — n8n,
    Make, Zapier. Poking it every 15 minutes would RUN their workflow for real,
    which could book appointments or email their customers."""
    seen = {"filters": []}

    class _Table:
        def select(self, *a): return self
        def eq(self, col, val): seen["filters"].append((col, val)); return self
        def limit(self, *a): return self
        def execute(self): return type("R", (), {"data": []})()

    monkeypatch.setattr(C, "get_supabase_client",
                        lambda: type("C", (), {"from_": lambda s, t: _Table()})())
    C._probe_booking_connections()
    assert ("provider", "calcom") in seen["filters"]
    assert ("status", "active") in seen["filters"]


def test_nothing_is_posted_anywhere(probe_env, monkeypatch):
    """The probe must be a read. A POST could create a real booking."""
    def _forbidden(*a, **kw):
        raise AssertionError("the probe made a write call")
    monkeypatch.setattr(C.httpx, "post", _forbidden, raising=False)
    C._probe_booking_connections()


def test_the_probe_is_bounded(probe_env):
    """One sweep must not turn into hundreds of outbound calls."""
    assert C._BOOKING_PROBE_MAX <= 50
