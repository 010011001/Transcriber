"""key_pool_health — the check that watches for provider-key exhaustion.

It spent its whole life dead: it GET'd the PUBLIC workers-health URL from
inside the box, where Cloudflare 403s the origin's own IP (and the internal URL
needs auth), so every run hit `except: return None`. It never fired once. These
tests exist so it cannot quietly go back to being decorative.
"""
import pytest

from hermes.sentry import checks as C


def _pool(monkeypatch, **status):
    base = {"total_keys": 10, "available_keys": 10, "cooling_keys": 0, "banned_keys": 0}
    base.update(status)

    class _Pool:
        @staticmethod
        def get_pool_status():
            return base

    monkeypatch.setattr("app.services.groq_key_pool.GroqKeyPool", lambda: _Pool())


def test_healthy_pool_is_silent(monkeypatch):
    _pool(monkeypatch)
    assert C._key_pool_health() is None


def test_a_couple_of_keys_cooling_is_normal(monkeypatch):
    """429s happen constantly under load and self-heal in 60s. Paging for that
    would mute the channel."""
    _pool(monkeypatch, available_keys=8, cooling_keys=2)
    assert C._key_pool_health() is None


def test_every_key_cooling_is_critical(monkeypatch):
    """0 available means callers block on acquire_key until max_wait expires and
    then fail — users are seeing errors right now."""
    _pool(monkeypatch, available_keys=0, cooling_keys=10)
    inc = C._key_pool_health()
    assert inc is not None and inc.severity == "critical"
    assert "exhausted" in inc.title.lower()


def test_a_banned_key_is_high_because_it_will_not_self_heal(monkeypatch):
    """Cooling clears itself; banned does not. Different problem, different
    urgency — someone has to replace the key."""
    _pool(monkeypatch, available_keys=9, banned_keys=1)
    inc = C._key_pool_health()
    assert inc is not None and inc.severity == "high"
    assert "banned" in inc.title.lower()


def test_nearly_exhausted_warns_before_it_is_too_late(monkeypatch):
    _pool(monkeypatch, available_keys=2, cooling_keys=8)
    inc = C._key_pool_health()
    assert inc is not None and inc.severity == "high"
    assert inc.metric["available"] == 2


def test_an_empty_pool_is_critical(monkeypatch):
    _pool(monkeypatch, total_keys=0, available_keys=0)
    inc = C._key_pool_health()
    assert inc is not None and inc.severity == "critical"


def test_it_does_not_reach_out_over_HTTP(monkeypatch):
    """The original bug. If this check ever makes a network call again it will
    be defeated by the same Cloudflare rule that killed it the first time."""
    def _boom(*a, **kw):
        raise AssertionError("key_pool_health must not make HTTP calls")

    monkeypatch.setattr(C.httpx, "get", _boom)
    _pool(monkeypatch, available_keys=0, cooling_keys=10)
    assert C._key_pool_health() is not None


def test_an_unreadable_pool_degrades_quietly(monkeypatch):
    def _boom():
        raise RuntimeError("pool unavailable")
    monkeypatch.setattr("app.services.groq_key_pool.GroqKeyPool", _boom)
    assert C._key_pool_health() is None
