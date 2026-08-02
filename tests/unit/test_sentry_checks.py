import time
import fakeredis
from hermes.sentry import checks
from hermes.sentry import checks as C


def test_registry_and_safe_run():
    @checks.check("dummy_ok", "pipeline")
    def _ok():
        return checks.Incident("dummy_ok", "pipeline", "low", "t", "d")

    @checks.check("dummy_boom", "pipeline")
    def _boom():
        raise RuntimeError("boom")

    by_key = {c.key: c for c in checks.REGISTRY}
    assert checks.run_check_safely(by_key["dummy_ok"]).severity == "low"
    assert checks.run_check_safely(by_key["dummy_boom"]) is None  # exception swallowed


def _seed_task(r, tid, status, age_sec=0, user="u1"):
    r.hset(f"task:{tid}", mapping={"task_id": tid, "status": status,
           "user_id": user, "created_at": str(time.time() - age_sec)})


def test_stuck_pending_fires(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    _seed_task(r, "t1", "pending", age_sec=1200)   # > 900s
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    inc = C._stuck_pending_tasks()
    assert inc and inc.severity == "high" and "1" in inc.detail


def test_stuck_pending_quiet_when_fresh(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    _seed_task(r, "t1", "pending", age_sec=10)
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    assert C._stuck_pending_tasks() is None


ORIGIN_URL = "http://api:8002/health"
PUBLIC_URL = "https://api.soundinked.com/health"


def _mock_urls(monkeypatch, ok_map, public_url=PUBLIC_URL):
    """Mock C._url_ok so each URL returns ok_map[url] (default False).

    Also pins BOTH probe URLs in settings. SENTRY_PUBLIC_HEALTH_URL ships empty
    (the in-box public probe is disabled — see the config comment), so tests of
    the public branch have to opt in explicitly rather than lean on a default
    that no longer exists. Pass public_url="" to exercise the shipped config.
    """
    from app.config import settings
    monkeypatch.setattr(settings, "SENTRY_ORIGIN_HEALTH_URL", ORIGIN_URL)
    monkeypatch.setattr(settings, "SENTRY_PUBLIC_HEALTH_URL", public_url)
    monkeypatch.setattr(C, "_url_ok", lambda url, timeout=5.0: ok_map.get(url, False))
    monkeypatch.setattr(C.time, "sleep", lambda *a, **k: None)


def test_external_probe_critical_when_origin_down(monkeypatch):
    # Origin (the EC2 service itself) unreachable → real critical page.
    _mock_urls(monkeypatch, {ORIGIN_URL: False, PUBLIC_URL: False})
    r = fakeredis.FakeStrictRedis(decode_responses=True)  # no deploy flag
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    inc = C._external_health_probe()
    assert inc and inc.severity == "critical"
    assert inc.metric["deploy_in_progress"] is False
    assert "origin_url" in inc.metric


def test_external_probe_ok_when_origin_healthy(monkeypatch):
    # Origin up AND public up → nothing.
    _mock_urls(monkeypatch, {ORIGIN_URL: True, PUBLIC_URL: True})
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    assert C._external_health_probe() is None


def test_external_probe_origin_recovers_on_retry(monkeypatch):
    # First origin probe fails, next succeeds → not enough strikes → no incident.
    calls = {"n": 0}

    def fake_ok(url, timeout=5.0):
        if url == ORIGIN_URL:
            calls["n"] += 1
            return calls["n"] != 1  # miss once, then healthy
        return True

    monkeypatch.setattr(C, "_url_ok", fake_ok)
    monkeypatch.setattr(C.time, "sleep", lambda *a, **k: None)
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    assert C._external_health_probe() is None


def test_external_probe_public_only_failure_is_low_not_page(monkeypatch):
    # Origin healthy but public (Cloudflare) unreachable → edge blip → LOW, no page.
    # Requires opting the public probe back in — it ships disabled.
    _mock_urls(monkeypatch, {ORIGIN_URL: True, PUBLIC_URL: False})
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    inc = C._external_health_probe()
    assert inc and inc.severity == "low"
    assert inc.metric["origin_healthy"] is True


def test_public_probe_is_disabled_by_default(monkeypatch):
    """The shipped config must NOT probe the public URL from inside the box.

    It ran for months returning 403 — Cloudflare blocks the origin's own IP —
    and produced 48 false 'edge unreachable' incidents in 24h, which was every
    incident Hermes logged that day. You cannot test the edge from behind it;
    .github/workflows/hermes-heartbeat.yml does it from off-box instead.
    """
    from app.config import settings
    assert settings.SENTRY_PUBLIC_HEALTH_URL == ""

    # Origin healthy, public would fail — must stay silent with the real config.
    _mock_urls(monkeypatch, {ORIGIN_URL: True, PUBLIC_URL: False}, public_url="")
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    assert C._external_health_probe() is None


def test_origin_failure_still_pages_with_the_public_probe_off(monkeypatch):
    """Disabling the noisy half must not blunt the half that matters."""
    _mock_urls(monkeypatch, {ORIGIN_URL: False}, public_url="")
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    inc = C._external_health_probe()
    assert inc and inc.severity == "critical"


def test_external_probe_downgrades_during_deploy(monkeypatch):
    # Origin down but a deploy is in progress → medium, not critical.
    _mock_urls(monkeypatch, {ORIGIN_URL: False, PUBLIC_URL: False})
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    r.set("sentry:deploy_in_progress", "1")
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    inc = C._external_health_probe()
    assert inc and inc.severity == "medium"
    assert inc.metric["deploy_in_progress"] is True


def test_redis_reachable_fires_on_failure(monkeypatch):
    class Boom:
        def ping(self):
            raise RuntimeError("down")
    monkeypatch.setattr(C, "sentry_redis", lambda: Boom())
    inc = C._redis_reachable()
    assert inc and inc.severity == "critical"


def test_worker_liveness_quiet_when_full(monkeypatch):
    monkeypatch.setattr(C, "_count_live_workers", lambda: (8, True))
    assert C._worker_liveness() is None


def test_worker_liveness_recovers_on_retry(monkeypatch):
    calls = {"n": 0}

    def fake_count():
        calls["n"] += 1
        return (0, False) if calls["n"] == 1 else (8, True)

    monkeypatch.setattr(C, "_count_live_workers", fake_count)
    monkeypatch.setattr(C.time, "sleep", lambda *a, **k: None)
    assert C._worker_liveness() is None


def test_worker_liveness_fires_critical_when_no_deploy(monkeypatch):
    monkeypatch.setattr(C, "_count_live_workers", lambda: (0, False))
    monkeypatch.setattr(C.time, "sleep", lambda *a, **k: None)
    r = fakeredis.FakeStrictRedis(decode_responses=True)  # no deploy flag set
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    inc = C._worker_liveness()
    assert inc and inc.severity == "critical"
    assert inc.metric["deploy_in_progress"] is False


def test_worker_liveness_downgrades_during_deploy(monkeypatch):
    monkeypatch.setattr(C, "_count_live_workers", lambda: (0, False))
    monkeypatch.setattr(C.time, "sleep", lambda *a, **k: None)
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    r.set("sentry:deploy_in_progress", "1")
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    inc = C._worker_liveness()
    assert inc and inc.severity == "medium"
    assert inc.metric["deploy_in_progress"] is True


def test_deploy_in_progress_helper(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    assert C._deploy_in_progress() is False
    r.set("sentry:deploy_in_progress", "1")
    assert C._deploy_in_progress() is True


# ── residential proxy (YouTube download tunnel) ──
def test_residential_proxy_down_fires(monkeypatch):
    import socket
    import app.config as appcfg
    monkeypatch.setattr(appcfg.settings, "URL_TRANSCRIPTION_ENABLED", True)
    monkeypatch.setenv("YTDLP_PROXY", "http://172.17.0.1:8890")
    monkeypatch.setattr(C, "_deploy_in_progress", lambda: False)
    monkeypatch.setattr(socket, "create_connection",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("refused")))
    inc = C._residential_proxy_down()
    assert inc and inc.severity == "high" and inc.metric["port"] == 8890


def test_residential_proxy_quiet_when_up(monkeypatch):
    import socket
    from unittest.mock import MagicMock
    import app.config as appcfg
    monkeypatch.setattr(appcfg.settings, "URL_TRANSCRIPTION_ENABLED", True)
    monkeypatch.setenv("YTDLP_PROXY", "http://172.17.0.1:8890")
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: MagicMock())
    assert C._residential_proxy_down() is None


def test_residential_proxy_skipped_when_url_disabled(monkeypatch):
    import app.config as appcfg
    monkeypatch.setattr(appcfg.settings, "URL_TRANSCRIPTION_ENABLED", False)
    monkeypatch.setenv("YTDLP_PROXY", "http://172.17.0.1:8890")
    assert C._residential_proxy_down() is None


# ── error firehose ──
def test_worker_task_failures_batches_then_no_resend(monkeypatch):
    import json
    import time as _t
    from hermes.sentry import alerting
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    sent = []
    monkeypatch.setattr(alerting, "send_worker_errors", lambda recs: sent.append(recs))

    r.lpush("hermes:errors", json.dumps(
        {"ts": _t.time(), "task": "app.worker.tasks.x",
         "exc_type": "ValueError", "exc": "boom"}))

    assert C._worker_task_failures() is None          # self-delivers, returns None
    assert len(sent) == 1 and len(sent[0]) == 1
    assert C._worker_task_failures() is None           # cursor advanced → nothing new
    assert len(sent) == 1
