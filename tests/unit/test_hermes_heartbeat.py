"""Hermes's dead-man's switch.

The failure being defended against is silence: if the hermes-worker dies, or
his model is retired, alerting stops and nothing distinguishes that from a
healthy platform. These tests pin the two halves — a beat is only published
when a sweep genuinely COMPLETES, and staleness surfaces as a failing status
an external watcher can act on.
"""
import json
import time

import pytest

from hermes.sentry import heartbeat, sweep


class FakeRedis:
    def __init__(self, initial=None):
        self.store = dict(initial or {})
        self.sets = []

    def set(self, k, v, ex=None):
        self.store[k] = v
        self.sets.append(k)

    def get(self, k):
        return self.store.get(k)


@pytest.fixture
def redis(monkeypatch):
    r = FakeRedis()
    monkeypatch.setattr("hermes.sentry.rediscli.sentry_redis", lambda: r)
    return r


def _beat_row(age_seconds=0, enabled=True, checks=13):
    return json.dumps({"ts": time.time() - age_seconds,
                       "checks_run": checks, "enabled": enabled})


# ── status() ───────────────────────────────────────────────────────────────

def test_fresh_beat_is_ok(redis):
    redis.store[heartbeat.BEAT_KEY] = _beat_row(age_seconds=30)
    st = heartbeat.status()
    assert st["status"] == "ok"
    assert heartbeat.is_healthy(st)
    assert st["age_seconds"] < 60


def test_old_beat_is_stale(redis):
    redis.store[heartbeat.BEAT_KEY] = _beat_row(age_seconds=4000)
    st = heartbeat.status()
    assert st["status"] == "stale"
    assert not heartbeat.is_healthy(st)


def test_no_beat_at_all_is_unknown(redis):
    st = heartbeat.status()
    assert st["status"] == "unknown"
    assert not heartbeat.is_healthy(st)


def test_unreadable_beat_is_unknown_not_ok(redis):
    """Garbage must never read as health."""
    redis.store[heartbeat.BEAT_KEY] = "not json"
    assert heartbeat.status()["status"] == "unknown"


def test_redis_down_is_unknown_not_ok(monkeypatch):
    """If we cannot even ask, we cannot vouch for him."""
    def _boom():
        raise RuntimeError("redis gone")
    monkeypatch.setattr("hermes.sentry.rediscli.sentry_redis", _boom)
    st = heartbeat.status()
    assert st["status"] == "unknown"
    assert not heartbeat.is_healthy(st)


def test_kill_switch_reports_failure_not_health(redis):
    """sentry.enabled=false means the platform is unmonitored. That is the
    thing worth being told about, so it must not read as 200."""
    redis.store[heartbeat.BEAT_KEY] = _beat_row(age_seconds=5, enabled=False)
    st = heartbeat.status()
    assert st["status"] == "monitoring_disabled"
    assert not heartbeat.is_healthy(st)


def test_deploy_in_progress_suppresses_staleness(redis):
    """A restart ripple must not trip the switch on every deploy."""
    redis.store[heartbeat.BEAT_KEY] = _beat_row(age_seconds=4000)
    redis.store[heartbeat.DEPLOY_FLAG_KEY] = "1"
    assert heartbeat.status()["status"] == "ok"


def test_status_leaks_nothing_beyond_liveness(redis):
    """The endpoint is unauthenticated; it must not advertise internals."""
    redis.store[heartbeat.BEAT_KEY] = _beat_row(age_seconds=5)
    assert set(heartbeat.status()) == {"status", "age_seconds"}


# ── beat() ─────────────────────────────────────────────────────────────────

def test_beat_writes_with_a_ttl_outliving_staleness(redis):
    heartbeat.beat(checks_run=13)
    st = json.loads(redis.store[heartbeat.BEAT_KEY])
    assert st["checks_run"] == 13 and st["enabled"] is True
    assert heartbeat.BEAT_TTL_SECONDS > 3600


def test_beat_never_raises_when_redis_is_down(monkeypatch):
    """Liveness reporting must not be able to break the sweep it reports on."""
    def _boom():
        raise RuntimeError("redis gone")
    monkeypatch.setattr("hermes.sentry.rediscli.sentry_redis", _boom)
    heartbeat.beat(checks_run=1)  # must not raise


def test_external_ping_is_skipped_while_monitoring_is_disabled(redis, monkeypatch):
    """Pinging the external watchdog with the kill switch on would tell it all
    is well while nothing is being checked."""
    pings = []
    monkeypatch.setattr(heartbeat.settings, "HERMES_HEARTBEAT_URL", "https://hc.example/abc")
    monkeypatch.setattr("httpx.get", lambda url, timeout=None: pings.append(url))

    heartbeat.beat(checks_run=0, enabled=False)
    assert pings == []

    heartbeat.beat(checks_run=13, enabled=True)
    assert pings == ["https://hc.example/abc"]


def test_external_ping_failure_does_not_break_the_beat(redis, monkeypatch):
    monkeypatch.setattr(heartbeat.settings, "HERMES_HEARTBEAT_URL", "https://hc.example/abc")

    def _boom(url, timeout=None):
        raise RuntimeError("network down")

    monkeypatch.setattr("httpx.get", _boom)
    heartbeat.beat(checks_run=13, enabled=True)
    assert heartbeat.BEAT_KEY in redis.store  # local beat still landed


# ── wiring into the sweep ──────────────────────────────────────────────────

def test_completed_sweep_beats(redis, monkeypatch):
    monkeypatch.setattr(sweep, "REGISTRY", [])
    monkeypatch.setattr(sweep.incidents, "active_keys", lambda: [])
    monkeypatch.setattr(sweep, "scfg", lambda: {"enabled": True})

    sweep.run_sweep()
    assert heartbeat.BEAT_KEY in redis.store
    assert json.loads(redis.store[heartbeat.BEAT_KEY])["enabled"] is True


def test_a_sweep_that_raises_does_NOT_beat(redis, monkeypatch):
    """The most important one. A half-dead Hermes must go stale rather than
    keep reporting health — otherwise the switch guards nothing."""
    monkeypatch.setattr(sweep, "scfg", lambda: {"enabled": True})
    monkeypatch.setattr(sweep, "REGISTRY", [object()])

    def _boom(chk):
        raise RuntimeError("check registry exploded")

    monkeypatch.setattr(sweep, "run_check_safely", _boom)

    with pytest.raises(RuntimeError):
        sweep.run_sweep()
    assert heartbeat.BEAT_KEY not in redis.store


def test_disabled_sweep_beats_but_flagged_disabled(redis, monkeypatch):
    monkeypatch.setattr(sweep, "scfg", lambda: {"enabled": False})
    sweep.run_sweep()
    assert json.loads(redis.store[heartbeat.BEAT_KEY])["enabled"] is False
    assert heartbeat.status()["status"] == "monitoring_disabled"
