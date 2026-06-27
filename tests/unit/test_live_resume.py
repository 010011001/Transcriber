"""Part B: resumable live sessions + ownership handover.

Guards that a reconnect re-attaches to the SAME session with NO new credit /
no new active-count, validates ownership, and that the owner-nonce handover
stops a stale (dropped) handler from finalizing a session a reconnect now owns.
"""
import fakeredis
import app.services.live_transcription_service as live_svc


def _fake_redis(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(live_svc, "get_redis_client", lambda: r)
    return r


def _seed_session(r, sid, user="u1", status="recording"):
    r.hset(f"{live_svc.SESSION_PREFIX}{sid}", mapping={
        "user_id": user, "status": status, "started_at": "1000.0",
        "credit_type": "pro", "minutes_per_credit": "60", "credits_consumed": "1",
        "coach_mode": "off", "coach_profile_id": "",
    })


# ── resume_session ────────────────────────────────────────────────
def test_resume_valid_session_no_side_effects(monkeypatch):
    r = _fake_redis(monkeypatch)
    _seed_session(r, "s1", user="u1")
    monkeypatch.setattr(live_svc, "_get_user_credit_info",
                        lambda uid: {"total_credits": 42, "tier": "pro"})
    # Spy: create_session / deduct must NOT be called on resume.
    monkeypatch.setattr(live_svc, "deduct_single_credit",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not deduct on resume")))

    info = live_svc.resume_session("s1", "u1")
    assert info and info["resumed"] is True
    assert info["session_id"] == "s1"
    assert info["started_at"] == 1000.0
    # active-count untouched (resume must not incr)
    assert r.get(live_svc.ACTIVE_COUNT_KEY) is None


def test_resume_foreign_owner_denied(monkeypatch):
    r = _fake_redis(monkeypatch)
    _seed_session(r, "s2", user="owner-a")
    assert live_svc.resume_session("s2", "attacker-b") is None


def test_resume_missing_session_returns_none(monkeypatch):
    _fake_redis(monkeypatch)
    assert live_svc.resume_session("nope", "u1") is None


def test_resume_finalized_session_returns_none(monkeypatch):
    r = _fake_redis(monkeypatch)
    _seed_session(r, "s3", user="u1", status="completed")
    assert live_svc.resume_session("s3", "u1") is None


def test_resume_flips_stopping_back_to_recording(monkeypatch):
    r = _fake_redis(monkeypatch)
    _seed_session(r, "s4", user="u1", status="stopping")
    monkeypatch.setattr(live_svc, "_get_user_credit_info",
                        lambda uid: {"total_credits": 1, "tier": "pro"})
    info = live_svc.resume_session("s4", "u1")
    assert info is not None
    assert r.hget(f"{live_svc.SESSION_PREFIX}s4", "status") == "recording"


# ── ownership handover ────────────────────────────────────────────
def test_owner_set_and_check(monkeypatch):
    _fake_redis(monkeypatch)
    live_svc.set_session_owner("s5", "nonce-A")
    assert live_svc.is_session_owner("s5", "nonce-A") is True
    assert live_svc.is_session_owner("s5", "nonce-B") is False


def test_owner_missing_defaults_true(monkeypatch):
    # No owner key set → fail-open so normal (non-reconnect) flows finalize.
    _fake_redis(monkeypatch)
    assert live_svc.is_session_owner("never-set", "whatever") is True


def test_handover_old_handler_loses_ownership(monkeypatch):
    # Simulate: handler A owns, then a reconnect (handler B) takes over.
    _fake_redis(monkeypatch)
    live_svc.set_session_owner("s6", "A")
    assert live_svc.is_session_owner("s6", "A") is True
    live_svc.set_session_owner("s6", "B")          # reconnect handover
    assert live_svc.is_session_owner("s6", "A") is False   # old handler: skip finalize
    assert live_svc.is_session_owner("s6", "B") is True


def test_clear_session_owner(monkeypatch):
    r = _fake_redis(monkeypatch)
    live_svc.set_session_owner("s7", "A")
    live_svc.clear_session_owner("s7")
    assert r.get(f"{live_svc.OWNER_PREFIX}s7") is None
