"""Unit tests for the public Voice AI REST API service (voice_api_service).

Covers the session lifecycle the /api/v1/voice-ai/* routes are built on:
  - start_session creates Redis state with the account's voice persona
  - run_turn: ownership guard, text turns, history-carrying replies
  - end_session: empty-session guard (no bill / no save), billing at
    ceil(elapsed / VOICE_AGENT_MIN_PER_CREDIT), transcript saved via
    voice_agent_service.save_voice_ai_transcript, idempotent cleanup
  - sweep: idle sessions are auto-ended and billed to LAST ACTIVITY
"""
import asyncio
import time

import fakeredis
import pytest

import app.services.voice_api_service as vapi


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def redis(monkeypatch):
    fake = fakeredis.FakeStrictRedis()
    monkeypatch.setattr(vapi, "get_redis_client", lambda: fake)
    return fake


@pytest.fixture
def quiet_persona(monkeypatch):
    import app.services.voice_agent_service as va
    monkeypatch.setattr(va, "get_persona", lambda pid: _async_value("PERSONA"))
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: "prof-1")


def _async_value(v):
    async def _c(*a, **k):
        return v
    return _c()


def _start(redis, user_id="user-1"):
    async def fake_get_persona(pid):
        return "PERSONA"
    import app.services.voice_agent_service as va
    orig = va.get_persona
    va.get_persona = lambda pid: fake_get_persona(pid)
    try:
        result = _run(vapi.start_session(user_id, {"full_name": "Rey", "email": "rey@x.com"}))
    finally:
        va.get_persona = orig
    return result


def test_start_session_creates_state(redis, monkeypatch):
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: "prof-1")
    result = _start(redis)
    sid = result["session_id"]
    assert result["minutes_per_credit"] >= 1
    session = vapi._get_session(sid)
    assert session["user_id"] == "user-1"
    assert session["status"] == "active"
    assert session["persona"] == "PERSONA"
    assert session["user_name"] == "Rey"


def test_run_turn_ownership_guard(redis, monkeypatch):
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: None)
    sid = _start(redis)["session_id"]
    with pytest.raises(vapi.VoiceApiError):
        _run(vapi.run_turn(sid, "someone-else", text="hi"))


def test_run_turn_text_reply_and_history(redis, monkeypatch):
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: None)
    sid = _start(redis)["session_id"]

    captured = {}

    async def fake_reply(user_text, history, persona, user_name=""):
        captured["history"] = list(history)
        captured["persona"] = persona
        captured["user_name"] = user_name
        return "Hello Rey!"

    import app.services.voice_agent_service as va
    monkeypatch.setattr(va, "generate_reply", fake_reply)

    out = _run(vapi.run_turn(sid, "user-1", text="Hi there", synthesize_audio=False))
    assert out["reply_text"] == "Hello Rey!"
    assert out["user_text"] == "Hi there"
    assert out["reply_audio_b64"] is None
    assert captured["persona"] == "PERSONA"
    assert captured["user_name"] == "Rey"

    # Second turn sees the first exchange in history.
    out2 = _run(vapi.run_turn(sid, "user-1", text="And again", synthesize_audio=False))
    roles = [t["role"] for t in captured["history"]]
    assert "assistant" in roles and roles.count("user") >= 2
    assert out2["reply_text"] == "Hello Rey!"

    turns = vapi._load_turns(sid)
    assert [t["role"] for t in turns] == ["user", "assistant", "user", "assistant"]


def test_run_turn_rejects_empty_input(redis, monkeypatch):
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: None)
    sid = _start(redis)["session_id"]
    with pytest.raises(vapi.VoiceApiError) as e:
        _run(vapi.run_turn(sid, "user-1", text="  "))
    assert e.value.status_code == 422


def test_end_empty_session_no_bill_no_save(redis, monkeypatch):
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: None)
    sid = _start(redis)["session_id"]

    billed = {"n": 0}
    saved = {"n": 0}
    import app.services.user_service as us
    import app.services.voice_agent_service as va
    monkeypatch.setattr(us, "consume_transcription_credit",
                        lambda *a, **k: billed.__setitem__("n", billed["n"] + 1))
    monkeypatch.setattr(va, "save_voice_ai_transcript",
                        lambda **k: saved.__setitem__("n", saved["n"] + 1))

    result = vapi.end_session(sid, "user-1")
    assert result["credits_used"] == 0
    assert result["turn_count"] == 0
    assert result["transcript_saved"] is False
    assert billed["n"] == 0 and saved["n"] == 0
    # Session is gone — a second end 404s.
    with pytest.raises(vapi.VoiceApiError):
        vapi.end_session(sid, "user-1")


def test_end_bills_elapsed_and_saves(redis, monkeypatch):
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: None)
    sid = _start(redis)["session_id"]

    # Simulate a 20-minute-old session with one exchange.
    redis.hset(vapi._session_key(sid), "started_at", str(time.time() - 20 * 60))
    vapi._append_turn(sid, {"role": "user", "start": 1, "end": 1, "text": "hi"})
    vapi._append_turn(sid, {"role": "assistant", "start": 2, "end": 2, "text": "hello"})

    billed = {}
    saved = {}
    import app.services.user_service as us
    import app.services.voice_agent_service as va
    monkeypatch.setattr(us, "consume_transcription_credit",
                        lambda uid, amount=None, **k: billed.update(uid=uid, amount=amount))
    monkeypatch.setattr(va, "save_voice_ai_transcript", lambda **k: saved.update(k))

    result = vapi.end_session(sid, "user-1")
    # 20 min at 15 min/credit => ceil = 2 credits.
    assert billed["amount"] == 2.0
    assert result["credits_used"] == 2
    assert result["transcript_saved"] is True
    assert saved["user_id"] == "user-1"
    assert len(saved["turns"]) == 2


def test_sweep_ends_idle_session_billed_to_last_activity(redis, monkeypatch):
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: None)
    sid = _start(redis)["session_id"]

    # 30-min-old session, last active 16 min ago (past the 10-min grace):
    # billable time is 14 min => 1 credit, not 30 min => 2.
    now = time.time()
    redis.hset(vapi._session_key(sid), mapping={
        "started_at": str(now - 30 * 60),
        "last_seen": str(now - 16 * 60),
    })
    vapi._append_turn(sid, {"role": "user", "start": 1, "end": 1, "text": "hi"})

    billed = {}
    import app.services.user_service as us
    import app.services.voice_agent_service as va
    monkeypatch.setattr(us, "consume_transcription_credit",
                        lambda uid, amount=None, **k: billed.update(amount=amount))
    monkeypatch.setattr(va, "save_voice_ai_transcript", lambda **k: None)

    ended = vapi.sweep_stale_voice_api_sessions()
    assert ended == 1
    assert billed["amount"] == 1.0
    assert vapi._get_session(sid) is None


def test_sweep_leaves_recently_active_sessions(redis, monkeypatch):
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: None)
    sid = _start(redis)["session_id"]
    ended = vapi.sweep_stale_voice_api_sessions()
    assert ended == 0
    assert vapi._get_session(sid)["status"] == "active"
