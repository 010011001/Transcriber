"""Uploads that were started and never finished must be written off.

A task row is created when the browser BEGINS uploading, so a closed tab
strands it at status=pending / step=uploading until the Redis key expires ~7
days later. Observed on production 2026-08-05 from one abandoned screen
recording: the user watched a job that would never finish and never fail, and
Hermes paged HIGH every 30 minutes for as long as the key lived.
"""
import time

import fakeredis
import pytest

from app.services import upload_sweeper as US


@pytest.fixture
def redis(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr("app.services.redis_service.get_redis_client", lambda: r)
    monkeypatch.setattr("hermes.sentry.rediscli.sentry_redis", lambda: r)
    import hermes.sentry.checks as C
    monkeypatch.setattr(C, "sentry_redis", lambda: r)
    return r


def _task(r, tid, *, status="pending", step="uploading", age_hours=3.0, name="clip.mp4"):
    r.hset(f"task:{tid}", mapping={
        "status": status, "step": step, "source_name": name,
        "created_at": str(time.time() - age_hours * 3600),
    })


# ── what gets swept ────────────────────────────────────────────────────────

def test_an_abandoned_upload_past_the_timeout_is_failed(redis):
    _task(redis, "t1", age_hours=3.0)
    assert US.sweep_stranded_uploads() == ["t1"]
    row = redis.hgetall("task:t1")
    assert row["status"] == "failed"
    assert "didn't finish" in row["error"]
    assert row["step"] == ""


def test_the_user_gets_something_they_can_act_on(redis):
    """A dead spinner tells them nothing. This has to say what to do."""
    _task(redis, "t1")
    US.sweep_stranded_uploads()
    err = redis.hgetall("task:t1")["error"].lower()
    assert "try again" in err
    assert "didn't finish" in err


def test_the_sweeper_does_not_GUESS_a_cause(redis):
    """The first draft said "the connection dropped or the tab was closed", and
    the very first real case it swept was neither — the tab stayed open and R2
    rejected the transfer. The browser now reports the true reason in seconds
    via /r2/fail, so anything reaching the sweeper is a case where NOBODY could
    report. Naming a cause there is just a plausible-sounding guess."""
    _task(redis, "t1")
    US.sweep_stranded_uploads()
    err = redis.hgetall("task:t1")["error"].lower()
    for guess in ("tab was closed", "connection dropped", "network error", "cancelled"):
        assert guess not in err, f"sweeper invented a cause: {guess!r}"


def test_it_leaves_the_inflight_set_honest(redis):
    from app.services.redis_service import INFLIGHT_SET_KEY
    redis.sadd(INFLIGHT_SET_KEY, "t1")
    _task(redis, "t1")
    US.sweep_stranded_uploads()
    assert "t1" not in redis.smembers(INFLIGHT_SET_KEY)


# ── what must NOT be swept ─────────────────────────────────────────────────

def test_an_upload_still_inside_the_window_is_left_alone(redis):
    """A 20 GB file on a bad line is legitimately slow. Failing someone's real
    upload is far worse than a stale row."""
    _task(redis, "t1", age_hours=1.0)
    assert US.sweep_stranded_uploads() == []
    assert redis.hgetall("task:t1")["status"] == "pending"


def test_a_task_a_worker_is_holding_is_never_touched(redis):
    """Past 'uploading' means the file arrived and it is the pipeline's job."""
    _task(redis, "t1", step="transcribing", age_hours=9.0)
    assert US.sweep_stranded_uploads() == []
    assert redis.hgetall("task:t1")["status"] == "pending"


def test_processing_and_completed_tasks_are_untouched(redis):
    _task(redis, "t1", status="processing", step="uploading", age_hours=9.0)
    _task(redis, "t2", status="completed", step="uploading", age_hours=9.0)
    assert US.sweep_stranded_uploads() == []


def test_a_task_with_no_created_at_is_skipped_not_guessed(redis):
    redis.hset("task:t1", mapping={"status": "pending", "step": "uploading"})
    assert US.sweep_stranded_uploads() == []


def test_the_threshold_is_two_hours():
    from app.config import settings
    assert settings.STRANDED_UPLOAD_TIMEOUT_SEC == 2 * 3600


# ── it must never take the beat down ───────────────────────────────────────

def test_one_bad_row_does_not_stop_the_sweep(redis):
    _task(redis, "good", age_hours=3.0)
    redis.set("task:weird", "not-a-hash")      # wrong type; hgetall will raise
    swept = US.sweep_stranded_uploads()
    assert "good" in swept


def test_redis_down_returns_empty_rather_than_raising(monkeypatch):
    def _boom():
        raise RuntimeError("redis gone")
    monkeypatch.setattr("app.services.redis_service.get_redis_client", _boom)
    assert US.sweep_stranded_uploads() == []


# ── and Hermes stops calling it a pipeline failure ─────────────────────────

def _check():
    from hermes.sentry.checks import _stuck_pending_tasks
    return _stuck_pending_tasks()


def test_a_single_abandoned_upload_no_longer_pages(redis):
    """The exact production case: one abandoned screen recording used to page
    HIGH every 30 minutes for a week."""
    _task(redis, "t1", age_hours=3.0)
    assert _check() is None


def test_a_genuinely_queued_task_still_pages_high(redis):
    """The signal this check exists for must survive the fix."""
    _task(redis, "t1", step="queued", age_hours=3.0)
    inc = _check()
    assert inc is not None and inc.severity == "high"
    assert "not processing" in inc.detail


def test_many_abandoned_uploads_warn_at_medium(redis, monkeypatch):
    """One is a closed tab. Several means the upload path itself is broken."""
    import hermes.sentry.checks as C
    monkeypatch.setattr(C, "scfg", lambda: {"stuck_pending_sec": 900, "abandoned_uploads": 3})
    for i in range(5):
        _task(redis, f"t{i}", age_hours=3.0)
    inc = _check()
    assert inc is not None and inc.severity == "medium"
    assert inc.metric["abandoned"] == 5


def test_a_real_stall_outranks_abandoned_uploads(redis, monkeypatch):
    """With both present, the actionable one must win."""
    import hermes.sentry.checks as C
    monkeypatch.setattr(C, "scfg", lambda: {"stuck_pending_sec": 900, "abandoned_uploads": 3})
    for i in range(5):
        _task(redis, f"a{i}", age_hours=3.0)
    _task(redis, "real", step="queued", age_hours=3.0)
    inc = _check()
    assert inc.severity == "high" and inc.metric["task_ids"] == ["real"]
