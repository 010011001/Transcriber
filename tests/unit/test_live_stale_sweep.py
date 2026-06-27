"""Grace-window + stale-session sweep: a dropped live session is left alive for
the reconnect window, then finalized by the sweep if nobody resumes — so the
transcript is saved instead of expiring from Redis."""
import time
import fakeredis
import app.services.live_transcription_service as live_svc


def _fake_redis(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(live_svc, "get_redis_client", lambda: r)
    return r


def _seed(r, sid, last_seen_ago, status="recording"):
    now = time.time()
    r.hset(f"{live_svc.SESSION_PREFIX}{sid}", mapping={
        "user_id": "u1", "status": status, "started_at": str(now - 300),
        "last_seen": str(now - last_seen_ago),
        "credit_type": "pro", "minutes_per_credit": "60", "credits_consumed": "1",
        "coach_mode": "off", "coach_profile_id": "",
    })


def test_sweep_skips_session_within_grace(monkeypatch):
    r = _fake_redis(monkeypatch)
    _seed(r, "fresh", last_seen_ago=10)  # well within grace
    calls = []
    monkeypatch.setattr(live_svc, "finalize_session", lambda s: calls.append(s))
    assert live_svc.sweep_stale_live_sessions() == 0
    assert calls == []  # not finalized — resume still possible


def test_sweep_finalizes_stale_session(monkeypatch):
    r = _fake_redis(monkeypatch)
    # Past grace (relative to the constant so this survives tuning).
    _seed(r, "stale", last_seen_ago=live_svc.STALE_SESSION_GRACE_SEC + 30)
    calls = []
    monkeypatch.setattr(live_svc, "finalize_session",
                        lambda s: calls.append(s) or {"segment_count": 0})
    assert live_svc.sweep_stale_live_sessions() == 1
    assert calls == ["stale"]


def test_sweep_ignores_non_recording(monkeypatch):
    r = _fake_redis(monkeypatch)
    _seed(r, "done", last_seen_ago=999, status="completed")
    calls = []
    monkeypatch.setattr(live_svc, "finalize_session", lambda s: calls.append(s))
    assert live_svc.sweep_stale_live_sessions() == 0
    assert calls == []


def test_sweep_mixed_only_stale_finalized(monkeypatch):
    r = _fake_redis(monkeypatch)
    _seed(r, "fresh1", last_seen_ago=5)
    _seed(r, "stale1", last_seen_ago=live_svc.STALE_SESSION_GRACE_SEC + 100)
    _seed(r, "fresh2", last_seen_ago=30)
    calls = []
    monkeypatch.setattr(live_svc, "finalize_session",
                        lambda s: calls.append(s) or {"segment_count": 0})
    assert live_svc.sweep_stale_live_sessions() == 1
    assert calls == ["stale1"]


def test_refresh_ttl_stamps_last_seen(monkeypatch):
    r = _fake_redis(monkeypatch)
    r.hset(f"{live_svc.SESSION_PREFIX}s", mapping={"user_id": "u1", "status": "recording"})
    before = r.hget(f"{live_svc.SESSION_PREFIX}s", "last_seen")
    live_svc.refresh_session_ttl("s")
    after = r.hget(f"{live_svc.SESSION_PREFIX}s", "last_seen")
    assert before is None and after is not None  # last_seen now stamped


def test_refresh_ttl_does_not_resurrect_deleted_session(monkeypatch):
    # Bug A: a heartbeat firing after the session was deleted must NOT recreate
    # the key (HSET on a missing key would resurrect a zombie hash).
    r = _fake_redis(monkeypatch)
    live_svc.refresh_session_ttl("ghost")  # key never existed
    assert not r.exists(f"{live_svc.SESSION_PREFIX}ghost")  # NOT resurrected


def test_sweep_deletes_zombie_session(monkeypatch):
    # Bug A self-heal: a session hash with only last_seen (no status/user_id) is
    # a zombie — the sweep must delete it, not skip it forever.
    r = _fake_redis(monkeypatch)
    r.hset(f"{live_svc.SESSION_PREFIX}zomb", "last_seen", str(time.time()))
    r.rpush(f"{live_svc.SEGMENTS_PREFIX}zomb", "{}")
    calls = []
    monkeypatch.setattr(live_svc, "finalize_session", lambda s: calls.append(s))
    live_svc.sweep_stale_live_sessions()
    assert not r.exists(f"{live_svc.SESSION_PREFIX}zomb")        # zombie deleted
    assert not r.exists(f"{live_svc.SEGMENTS_PREFIX}zomb")       # segments too
    assert calls == []                                          # not "finalized"


def test_grace_well_below_ttl_invariant():
    # Bug B: the sweep must comfortably finalize before Redis expires the key.
    # Invariant: GRACE + 2 sweep cycles (60s each) < TTL.
    assert live_svc.STALE_SESSION_GRACE_SEC + 120 < live_svc.SESSION_HEARTBEAT_TTL
