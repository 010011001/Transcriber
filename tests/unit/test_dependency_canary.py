"""Dependency canaries.

The bug being defended against: a provider retires a model, our code catches
the error and returns nothing, and a paid feature is dead for 13 days while
every dashboard stays green. So the tests care most about the PERMANENT vs
TRANSIENT split — pages instantly for the silent-and-forever kind, stays quiet
for a 429 — and about one bad probe never taking down the rest.
"""
import json
import time

import fakeredis
import pytest

from app.services import dependency_canary as DC


@pytest.fixture
def redis(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr("app.services.redis_service.get_redis_client", lambda: r)
    monkeypatch.setattr("hermes.sentry.rediscli.sentry_redis", lambda: r)
    import hermes.sentry.checks as C
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    return r


def _check():
    from hermes.sentry.checks import _dependency_canary
    return _dependency_canary()


def _publish(redis, results, ts=None):
    redis.set(DC.REDIS_STATE_KEY, json.dumps({
        "ts": ts if ts is not None else time.time(),
        "results": results,
        "failing": [r["name"] for r in results if not r["ok"]],
    }))


# ── permanent vs transient: the whole point ────────────────────────────────

@pytest.mark.parametrize("err", [
    "model 'ministral-3:8b' not found",
    "this model has been retired",
    "unknown model",
    "HTTP 401 invalid api key",
    "403 Forbidden",
])
def test_silent_and_forever_failures_are_classified_permanent(err):
    assert DC._classify(err) == "permanent"


@pytest.mark.parametrize("err", [
    "429 too many requests",
    "read timeout",
    "connection reset by peer",
    "HTTP 503 service unavailable",
])
def test_self_healing_failures_are_classified_transient(err):
    assert DC._classify(err) == "transient"


def test_a_permanent_failure_pages_immediately(redis):
    """No streak required — a retired model will never come back on its own."""
    _publish(redis, [
        {"name": "groq", "ok": False, "kind": "permanent",
         "error": "model(s) no longer offered: whisper-large-v3 (not found)", "streak": 1},
    ])
    inc = _check()
    assert inc is not None and inc.severity == "critical"
    assert "groq" in inc.metric["permanent"]


def test_a_single_transient_failure_stays_quiet(redis):
    """A watchdog that pages on one 429 gets muted, and then it protects nothing."""
    _publish(redis, [{"name": "groq", "ok": False, "kind": "transient",
                      "error": "429 too many requests", "streak": 1}])
    assert _check() is None


def test_a_persistent_transient_failure_escalates(redis):
    _publish(redis, [{"name": "groq", "ok": False, "kind": "transient",
                      "error": "timeout", "streak": 3}])
    inc = _check()
    assert inc is not None and inc.severity == "high"


def test_all_healthy_is_silent(redis):
    _publish(redis, [{"name": "groq", "ok": True}, {"name": "dodo", "ok": True}])
    assert _check() is None


def test_a_stopped_canary_is_reported(redis):
    _publish(redis, [{"name": "groq", "ok": True}], ts=time.time() - 6 * 3600)
    inc = _check()
    assert inc is not None and inc.severity == "medium"
    assert "stopped running" in inc.title


def test_no_state_yet_is_silent(redis):
    assert _check() is None


# ── the runner ─────────────────────────────────────────────────────────────

def test_one_exploding_probe_does_not_stop_the_others(redis, monkeypatch):
    def _boom():
        raise RuntimeError("probe itself is broken")

    monkeypatch.setattr(DC, "PROBES", [("bad", _boom), ("good", lambda: DC._ok("good"))])
    monkeypatch.setattr(DC, "_probe_ollama_models", lambda: [DC._ok("ollama:x")])

    state = DC.run_canary()
    names = {r["name"] for r in state["results"]}
    assert names == {"bad", "good", "ollama:x"}
    assert "bad" in state["failing"] and "good" not in state["failing"]


def test_streaks_accumulate_then_reset(redis, monkeypatch):
    monkeypatch.setattr(DC, "_probe_ollama_models", lambda: [])
    failing = [("groq", lambda: DC._fail("groq", "timeout"))]
    healthy = [("groq", lambda: DC._ok("groq"))]

    monkeypatch.setattr(DC, "PROBES", failing)
    assert DC.run_canary()["results"][0]["streak"] == 1
    assert DC.run_canary()["results"][0]["streak"] == 2

    monkeypatch.setattr(DC, "PROBES", healthy)
    assert DC.run_canary()["results"][0]["streak"] == 0


def test_state_is_published_for_the_check_to_read(redis, monkeypatch):
    monkeypatch.setattr(DC, "PROBES", [("groq", lambda: DC._ok("groq"))])
    monkeypatch.setattr(DC, "_probe_ollama_models", lambda: [])
    DC.run_canary()
    assert json.loads(redis.get(DC.REDIS_STATE_KEY))["results"][0]["name"] == "groq"


def test_run_canary_survives_redis_being_down(monkeypatch):
    """It runs inside a beat task next to real work; it must never throw."""
    def _boom():
        raise RuntimeError("redis gone")
    monkeypatch.setattr("app.services.redis_service.get_redis_client", _boom)
    monkeypatch.setattr(DC, "PROBES", [("groq", lambda: DC._ok("groq"))])
    monkeypatch.setattr(DC, "_probe_ollama_models", lambda: [])
    DC.run_canary()  # must not raise


# ── config-vs-reality, which is the failure mode that actually happens ─────

def _groq_key_from_pool(monkeypatch, key="pool-key-1"):
    """Prod loads GROQ_API_KEY_1..10 into a pool and leaves the legacy single
    key EMPTY, so the probe must go through the pool like every real call site."""
    class _Pool:
        def acquire_key(self, max_wait=10.0):
            return key
    monkeypatch.setattr("app.services.groq_key_pool.GroqKeyPool", _Pool)


def test_groq_probe_fails_when_a_configured_model_is_missing(monkeypatch):
    """Groq being UP is not the question. 'Is whisper-large-v3 still offered?' is."""
    class _R:
        status_code = 200
        text = ""
        @staticmethod
        def json():
            return {"data": [{"id": "some-other-model"}]}

    _groq_key_from_pool(monkeypatch)
    monkeypatch.setattr("httpx.get", lambda *a, **kw: _R())

    row = DC._probe_groq_models()
    assert row["ok"] is False
    assert row["kind"] == "permanent"
    assert "whisper-large-v3" in row["error"]


def test_groq_probe_passes_when_the_models_are_present(monkeypatch):
    from app.config import settings
    from app.services.groq_whisper import GroqWhisperService

    class _R:
        status_code = 200
        text = ""
        @staticmethod
        def json():
            return {"data": [{"id": GroqWhisperService.MODEL},
                             {"id": settings.GROQ_ORPHEUS_MODEL}]}

    _groq_key_from_pool(monkeypatch)
    monkeypatch.setattr("httpx.get", lambda *a, **kw: _R())
    assert DC._probe_groq_models()["ok"] is True


def test_groq_probe_uses_the_POOL_not_the_legacy_single_key(monkeypatch):
    """Regression for a false positive the canary produced on its first live
    run: it read settings.GROQ_API_KEY (empty in prod) and declared a perfectly
    healthy Groq broken. A canary that cries wolf about a working provider is
    worse than not having one."""
    from app.config import settings
    from app.services.groq_whisper import GroqWhisperService

    seen = {}

    class _R:
        status_code = 200
        text = ""
        @staticmethod
        def json():
            return {"data": [{"id": GroqWhisperService.MODEL},
                             {"id": settings.GROQ_ORPHEUS_MODEL}]}

    def _get(url, headers=None, timeout=None):
        seen["auth"] = (headers or {}).get("Authorization", "")
        return _R()

    _groq_key_from_pool(monkeypatch, key="pool-key-7")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")   # exactly like production
    monkeypatch.setattr("httpx.get", _get)

    assert DC._probe_groq_models()["ok"] is True
    assert seen["auth"] == "Bearer pool-key-7"


def test_an_unset_credential_is_permanent_not_transient(monkeypatch):
    """It will never appear on its own, so waiting three runs to say so is
    pointless delay."""
    from app.config import settings

    class _EmptyPool:
        def acquire_key(self, max_wait=10.0):
            raise RuntimeError("no keys")

    monkeypatch.setattr("app.services.groq_key_pool.GroqKeyPool", _EmptyPool)
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    row = DC._probe_groq_models()
    assert row["ok"] is False and row["kind"] == "permanent"


def test_missing_credentials_are_reported_not_skipped(monkeypatch):
    """An unset key must not read as healthy — that is how you discover at 3am
    that alerting was never configured."""
    from app.config import settings
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "")
    assert DC._probe_telegram()["ok"] is False
    assert DC._probe_resend()["ok"] is False
