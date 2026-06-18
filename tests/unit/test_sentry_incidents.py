import fakeredis
import pytest
from unittest.mock import MagicMock
from hermes.sentry import incidents
from hermes.sentry.checks import Incident


@pytest.fixture
def fake_redis(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(incidents, "get_redis_client", lambda: r)
    return r


def test_should_alert_new_then_cooldown(fake_redis):
    assert incidents.should_alert("c1", "high") is True   # new
    incidents.open_incident("c1", "high")
    assert incidents.should_alert("c1", "high") is False  # within cooldown, same severity


def test_should_alert_on_escalation(fake_redis):
    incidents.open_incident("c1", "low")
    assert incidents.should_alert("c1", "critical") is True  # severity escalated


def test_active_keys_and_resolve(fake_redis, monkeypatch):
    monkeypatch.setattr(incidents, "get_supabase_client", lambda: MagicMock())
    incidents.open_incident("c1", "high")
    incidents.open_incident("c2", "low")
    assert set(incidents.active_keys()) == {"c1", "c2"}
    incidents.resolve("c1")
    assert set(incidents.active_keys()) == {"c2"}


def test_digest_pending_roundtrip(fake_redis):
    incidents.mark_for_digest("i1")
    incidents.mark_for_digest("i2")
    assert set(incidents.pending_digest()) == {"i1", "i2"}
    incidents.mark_digested(["i1", "i2"])
    assert incidents.pending_digest() == []
