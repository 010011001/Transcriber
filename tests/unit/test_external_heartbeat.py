"""The watchdog that can be switched off by somebody else's billing page.

Hermes watches the platform. A GitHub Actions cron watched Hermes. On
2026-08-06 the repo's Actions minutes ran out and every workflow began failing
two seconds in, before a single step executed — so the watchdog produced no
step, and therefore no alert. It was dead for over a day and said nothing.

A monitor is allowed to fail. It is not allowed to fail QUIETLY. These tests
cover the outbound ping that replaces it, and the check that notices when that
ping is missing or broken.
"""
import json
import time

import pytest

import hermes.sentry.checks as checks
import hermes.sentry.heartbeat as hb


class FakeRedis:
    """Enough Redis to record a ping. Mirrors the calls heartbeat.py makes."""

    def __init__(self):
        self.store = {}

    def set(self, key, value, ex=None):
        self.store[key] = value

    def get(self, key):
        return self.store.get(key)


@pytest.fixture
def redis(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr("hermes.sentry.rediscli.sentry_redis", lambda: fake)
    return fake


def _incident():
    chk = next(c for c in checks.REGISTRY if c.key == "external_heartbeat")
    return chk.run()


# ── the ping itself ────────────────────────────────────────────────────────

def test_a_configured_url_is_pinged_on_every_completed_sweep(redis, monkeypatch):
    monkeypatch.setattr(hb.settings, "HERMES_HEARTBEAT_URL", "https://hc.example/abc")
    called = {}

    class FakeResponse:
        status_code = 200

    def record(url, timeout=None):
        called["url"] = url
        return FakeResponse()
    monkeypatch.setattr("httpx.get", record)
    hb.beat(checks_run=19, enabled=True)
    assert called["url"] == "https://hc.example/abc"
    assert hb.ping_status()["result"] == "ok"


def test_a_sweep_that_did_not_run_does_not_ping(redis, monkeypatch):
    """Pinging while monitoring is disabled tells the external watchdog that
    everything is fine when nothing is being checked — the worst possible lie
    for this particular wire."""
    monkeypatch.setattr(hb.settings, "HERMES_HEARTBEAT_URL", "https://hc.example/abc")
    monkeypatch.setattr("httpx.get", lambda *a, **k: pytest.fail("pinged anyway"))
    hb.beat(checks_run=0, enabled=False)


def test_a_ping_failure_never_breaks_the_sweep(redis, monkeypatch):
    monkeypatch.setattr(hb.settings, "HERMES_HEARTBEAT_URL", "https://hc.example/abc")

    def boom(*a, **k):
        raise OSError("no route to host")
    monkeypatch.setattr("httpx.get", boom)
    hb.beat(checks_run=19, enabled=True)          # must not raise
    assert hb.ping_status()["result"].startswith("error")


def test_a_rejected_ping_is_not_recorded_as_success(redis, monkeypatch):
    """A 404 means the watchdog was deleted at the other end. The request
    succeeded; the heartbeat did not."""
    monkeypatch.setattr(hb.settings, "HERMES_HEARTBEAT_URL", "https://hc.example/gone")

    class Gone:
        status_code = 404
    monkeypatch.setattr("httpx.get", lambda url, timeout=None: Gone())
    hb.beat(checks_run=19, enabled=True)
    assert hb.ping_status()["result"] == "http_404"


# ── the check that watches the watchman ────────────────────────────────────

def test_an_unset_url_is_reported_not_ignored(redis, monkeypatch):
    """The whole failure being fixed here. A watchdog nobody configured looks
    exactly like a watchdog that is working."""
    monkeypatch.setattr(hb.settings, "HERMES_HEARTBEAT_URL", "")
    hb.beat(checks_run=19, enabled=True)
    incident = _incident()
    assert incident is not None
    assert "healthchecks.io" in incident.detail, "no instruction on how to fix it"
    assert incident.severity in ("low", "medium"), "nothing is actually DOWN"


def test_a_broken_ping_is_reported(redis, monkeypatch):
    redis.set(hb.PING_KEY, json.dumps({"ts": time.time(), "result": "error: ConnectError"}))
    assert _incident() is not None


def test_a_working_ping_is_silent(redis):
    redis.set(hb.PING_KEY, json.dumps({"ts": time.time(), "result": "ok"}))
    assert _incident() is None


def test_a_fresh_process_is_not_an_incident(redis):
    """No ping recorded yet means the first sweep has not finished — a starting
    container, not a fault. Alerting on it would fire on every deploy."""
    assert _incident() is None


def test_unreadable_redis_is_left_to_the_check_that_owns_it(redis, monkeypatch):
    def boom():
        raise ConnectionError("redis down")
    monkeypatch.setattr("hermes.sentry.rediscli.sentry_redis", boom)
    assert _incident() is None, "duplicates the redis_reachable incident"


# ── the workflows that share a budget ──────────────────────────────────────

def _workflow(name):
    import yaml
    from pathlib import Path
    return yaml.safe_load(Path(f".github/workflows/{name}").read_text(encoding="utf-8"))


def _triggers(doc):
    # PyYAML reads a bare `on:` key as the boolean True.
    return doc.get(True) or doc.get("on")


def test_the_test_suite_does_not_run_twice_on_every_push():
    """CI on push AND deploy.yml calling CI meant four test jobs where two
    would do. Fifty pushes in six days, from the same 2000-minute pool that
    pays for the watchdog."""
    assert "push" not in _triggers(_workflow("ci.yml")), \
        "ci.yml runs on push again; deploy.yml already calls it"


def test_main_is_still_gated_by_the_suite():
    """Removing the push trigger must not remove the gate."""
    deploy = _workflow("deploy.yml")
    assert deploy["jobs"]["test"]["uses"].endswith("ci.yml")
    assert deploy["jobs"]["deploy"]["needs"] == "test"
    assert "workflow_call" in _triggers(_workflow("ci.yml"))


def test_superseded_test_runs_are_cancelled():
    ci = _workflow("ci.yml")
    assert ci["concurrency"]["cancel-in-progress"] is True


def test_a_deploy_is_never_cancelled_midway():
    """Queue them, do not kill them. Cancelling during the SSH step could stop
    deploy.sh halfway through restarting thirteen containers, and half a deploy
    is worse than a duplicate one."""
    deploy = _workflow("deploy.yml")
    assert deploy["concurrency"]["cancel-in-progress"] is False
