import fakeredis
import pytest
from unittest.mock import MagicMock
from hermes.sentry import incidents
from hermes.sentry.checks import Incident


@pytest.fixture
def fake_redis(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(incidents, "sentry_redis", lambda: r)
    return r


def test_sentry_redis_client_is_decoded(monkeypatch):
    """Regression: the prod crash was the sentry using the shared bytes client.
    Its own client MUST be decode_responses=True, or active_keys() splits bytes
    with a str prefix and the whole sweep dies."""
    import hermes.sentry.rediscli as rc
    captured = {}
    monkeypatch.setattr(rc.redis, "from_url",
                        lambda url, **kw: captured.update(kw) or object())
    rc._client = None  # reset singleton
    rc.sentry_redis()
    assert captured.get("decode_responses") is True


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
