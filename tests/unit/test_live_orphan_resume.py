"""Orphaned-session preflight: a dropped session is offered as resumable
(not a hard block), and stopping it clears the block."""
import time
import fakeredis
import app.services.live_transcription_service as live_svc

_CREDIT = {
    "total_credits": 9, "tier": "pro", "credit_type": "pro", "minutes_per_credit": 60,
    "can_use_live": True, "free_credits": 0, "basic_credits": 0, "pro_credits": 9,
}


def _setup(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(live_svc, "get_redis_client", lambda: r)
    monkeypatch.setattr(live_svc, "_get_user_credit_info", lambda uid: dict(_CREDIT))
    return r


def _seed_recording(r, sid, user):
    now = time.time()
    r.hset(f"{live_svc.SESSION_PREFIX}{sid}", mapping={
        "user_id": user, "status": "recording", "started_at": str(now - 100),
        "last_seen": str(now - 15), "credit_type": "pro", "minutes_per_credit": "60",
        "credits_consumed": "1", "coach_mode": "off", "coach_profile_id": "",
    })


def test_preflight_flags_orphan_session(monkeypatch):
    r = _setup(monkeypatch)
    _seed_recording(r, "orphan1", "userA")
    pf = live_svc.preflight_check("userA")
    assert pf["can_start"] is False
    assert pf["resumable_session_id"] == "orphan1"
    # Wording must NOT over-promise a resume the UI can't deliver — it tells the
    # user the previous session was saved and to stop it to start fresh.
    assert "saved" in (pf["reason"] or "").lower()
    assert "resume" not in (pf["reason"] or "").lower()


def test_preflight_clean_when_no_session(monkeypatch):
    _setup(monkeypatch)
    pf = live_svc.preflight_check("userA")
    assert pf["can_start"] is True
    assert not pf.get("resumable_session_id")


def test_preflight_orphan_is_per_user(monkeypatch):
    r = _setup(monkeypatch)
    _seed_recording(r, "orphanB", "userB")
    # userA has no session → can start; userB is blocked with resume offer
    assert live_svc.preflight_check("userA")["can_start"] is True
    pfb = live_svc.preflight_check("userB")
    assert pfb["can_start"] is False and pfb["resumable_session_id"] == "orphanB"
