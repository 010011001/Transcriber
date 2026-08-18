"""Telemetry for deliberately-swallowed errors.

The whole point is that these call sites keep swallowing — the value is that
somebody finally COUNTS them. So the tests care about two things above all:
`swallow()` can never raise (it replaces `pass` in paths chosen because failure
there is survivable), and Hermes turns the counts into an alert exactly once
rather than every two minutes.
"""
import time

import fakeredis
import pytest

from app.services import silent_errors as SE


@pytest.fixture
def redis(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr("app.services.redis_service.get_redis_client", lambda: r)
    # silent_errors.snapshot() imports sentry_redis inside the function, so
    # patching the source module reaches it. checks.py binds the name at import
    # time, so it needs patching on the checks module too — otherwise the check
    # silently talks to real Redis and every assertion here is meaningless.
    monkeypatch.setattr("hermes.sentry.rediscli.sentry_redis", lambda: r)
    import hermes.sentry.checks as C
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    return r


# ── swallow() ──────────────────────────────────────────────────────────────

def test_records_a_fingerprint(redis):
    SE.swallow(ValueError("boom"), "billing.ledger")
    rows = SE.snapshot()
    assert len(rows) == 1
    assert rows[0]["site"] == "billing.ledger"
    assert rows[0]["exc_type"] == "ValueError"
    assert rows[0]["count"] == 1
    assert rows[0]["sample"] == "boom"


def test_repeats_increment_one_fingerprint(redis):
    for _ in range(5):
        SE.swallow(ValueError("boom"), "billing.ledger")
    rows = SE.snapshot()
    assert len(rows) == 1 and rows[0]["count"] == 5


def test_same_site_different_exception_is_a_distinct_fingerprint(redis):
    """A site that starts throwing a NEW exception type is the interesting
    signal — it must not be hidden inside an existing counter."""
    SE.swallow(ValueError("a"), "billing.ledger")
    SE.swallow(ConnectionError("b"), "billing.ledger")
    assert len({r["fingerprint"] for r in SE.snapshot()}) == 2


def test_first_ts_is_not_overwritten_by_later_hits(redis):
    SE.swallow(ValueError("a"), "s")
    first = SE.snapshot()[0]["first_ts"]
    time.sleep(0.01)
    SE.swallow(ValueError("b"), "s")
    row = SE.snapshot()[0]
    assert row["first_ts"] == first
    assert row["last_ts"] >= first


def test_sample_is_truncated(redis):
    SE.swallow(ValueError("x" * 5000), "s")
    assert len(SE.snapshot()[0]["sample"]) <= SE.SAMPLE_MAX


def test_context_is_recorded_but_bounded(redis):
    SE.swallow(ValueError("b"), "s", user_id="u1", pack="mega")
    raw = redis.hgetall(f"{SE.FP_PREFIX}{SE.fingerprint('s', ValueError())}")
    assert raw.get("ctx_user_id") == "u1" and raw.get("ctx_pack") == "mega"


# ── it must never raise. this is the load-bearing property. ────────────────

def test_never_raises_when_redis_is_down(monkeypatch):
    def _boom():
        raise RuntimeError("redis gone")
    monkeypatch.setattr("app.services.redis_service.get_redis_client", _boom)
    SE.swallow(ValueError("boom"), "s")   # must not raise


def test_never_raises_when_redis_returns_none(monkeypatch):
    monkeypatch.setattr("app.services.redis_service.get_redis_client", lambda: None)
    SE.swallow(ValueError("boom"), "s")


def test_never_raises_on_a_weird_exception(redis):
    class Nasty(Exception):
        def __str__(self):
            raise RuntimeError("even __str__ is broken")
    SE.swallow(Nasty(), "s")  # must not raise


def test_snapshot_survives_a_stale_index_entry(redis):
    """The hash TTLs out before the index member — snapshot must skip, not crash."""
    SE.swallow(ValueError("a"), "s")
    fp = SE.snapshot()[0]["fingerprint"]
    redis.delete(f"{SE.FP_PREFIX}{fp}")
    assert SE.snapshot() == []


# ── the Hermes check ───────────────────────────────────────────────────────

def _check():
    from hermes.sentry.checks import _silent_errors
    return _silent_errors()


def test_no_errors_means_no_incident(redis):
    assert _check() is None


def test_a_new_fingerprint_raises_medium(redis):
    SE.swallow(ValueError("boom"), "billing.ledger")
    inc = _check()
    assert inc is not None
    assert inc.severity == "medium"
    assert "billing.ledger" in inc.detail


def test_the_same_fingerprint_does_not_alert_twice(redis):
    """The regression that matters. 48 duplicate incidents a day is what this
    whole effort started from — a new-error alert that repeats every sweep
    would recreate it."""
    SE.swallow(ValueError("boom"), "billing.ledger")
    assert _check() is not None
    assert _check() is None
    SE.swallow(ValueError("boom"), "billing.ledger")
    assert _check() is None


def test_a_genuinely_new_site_alerts_even_after_an_earlier_one(redis):
    SE.swallow(ValueError("a"), "site.one")
    assert _check() is not None
    SE.swallow(ValueError("b"), "site.two")
    inc = _check()
    assert inc is not None and "site.two" in inc.detail


def test_a_spike_in_a_known_fingerprint_raises_high(redis, monkeypatch):
    from hermes.sentry import checks as C
    monkeypatch.setattr(C, "scfg", lambda: {"silent_spike": 10})

    SE.swallow(ValueError("boom"), "billing.ledger")
    assert _check().severity == "medium"      # first sighting
    assert _check() is None                   # baseline recorded

    for _ in range(15):
        SE.swallow(ValueError("boom"), "billing.ledger")
    inc = _check()
    assert inc is not None and inc.severity == "high"
    assert inc.metric["delta"] >= 10


def test_slow_growth_below_the_threshold_stays_quiet(redis, monkeypatch):
    from hermes.sentry import checks as C
    monkeypatch.setattr(C, "scfg", lambda: {"silent_spike": 50})

    SE.swallow(ValueError("boom"), "s")
    _check(); _check()
    for _ in range(5):
        SE.swallow(ValueError("boom"), "s")
    assert _check() is None


def test_check_degrades_quietly_when_redis_is_unavailable(monkeypatch):
    def _boom():
        raise RuntimeError("redis gone")
    monkeypatch.setattr("hermes.sentry.rediscli.sentry_redis", _boom)
    monkeypatch.setattr("app.services.redis_service.get_redis_client", _boom)
    import hermes.sentry.checks as C
    monkeypatch.setattr(C, "sentry_redis", _boom)
    assert _check() is None


# ── the instrumented call sites still behave like `pass` ───────────────────

def test_instrumented_site_does_not_change_behaviour(redis, monkeypatch):
    """payments._grant_addon_credits must still grant credits when the ledger
    write fails — the swallow is telemetry, not control flow."""
    from app.routes import payments as pay
    from app.services import user_service as us

    granted = {}
    # Patch user_service, not payments: since 2026-08-18 the grant goes through
    # user_service.add_credits so it runs under lock:user_credits (an unlocked
    # grant silently destroyed credits a customer had just paid for — see
    # tests/unit/test_credit_lock_concurrency.py). The read/write seam moved
    # with it; what this test asserts is unchanged.
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"addon_credits": 100.0})
    monkeypatch.setattr(us, "update_user_profile",
                        lambda uid, patch: granted.update(patch))
    monkeypatch.setattr("app.services.credit_ledger_service.record_transaction",
                        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("ledger down")))

    pay._grant_addon_credits("u1", 400, "boost")

    assert granted["addon_credits"] == 500.0          # credits still granted
    rows = SE.snapshot()
    assert any(r["site"] == "payments.grant_addon.ledger" for r in rows)
