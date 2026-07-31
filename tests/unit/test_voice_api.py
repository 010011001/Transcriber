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
import math
from app.config import settings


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
    # 2026-07-31: 3 credits per started 3-min block (cent credit).
    assert result["block_minutes"] >= 1
    assert result["credits_per_block"] == settings.VOICE_AGENT_CREDITS_PER_BLOCK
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

    # Simulate a 17-minute-old session with one exchange. 17 is deliberately
    # NOT a multiple of the block size (3 min as of 2026-07-31, 5 before), so
    # the seconds that elapse during the test can't tip ceil() over a boundary.
    redis.hset(vapi._session_key(sid), "started_at", str(time.time() - 17 * 60))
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
    # Derived from config so a block-size change reprices the test with the
    # product instead of silently failing it: 17 min / 3-min blocks = 6 blocks
    # x the per-block credits.
    expected = math.ceil(17 / settings.VOICE_AGENT_BLOCK_MINUTES) * settings.VOICE_AGENT_CREDITS_PER_BLOCK
    assert billed["amount"] == expected
    assert result["credits_used"] == expected
    assert result["transcript_saved"] is True
    assert saved["user_id"] == "user-1"
    assert len(saved["turns"]) == 2


def test_sweep_ends_idle_session_billed_to_last_activity(redis, monkeypatch):
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: None)
    sid = _start(redis)["session_id"]

    # 30-min-old session, last active 16 min ago (past the 10-min grace):
    # billable time is 14 min, NOT the full 30 — that is the point of the test.
    # 14 min / 3-min blocks = 5 started blocks, priced from config.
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
    assert billed["amount"] == (
        math.ceil(14 / settings.VOICE_AGENT_BLOCK_MINUTES)
        * settings.VOICE_AGENT_CREDITS_PER_BLOCK
    )
    assert vapi._get_session(sid) is None


def test_sweep_leaves_recently_active_sessions(redis, monkeypatch):
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: None)
    sid = _start(redis)["session_id"]
    ended = vapi.sweep_stale_voice_api_sessions()
    assert ended == 0
    assert vapi._get_session(sid)["status"] == "active"


# ── Concurrent double-end race (round-2 pentest finding) ─────────────────────

def test_concurrent_end_bills_and_saves_exactly_once(redis, monkeypatch):
    """N /end calls racing (network-retry client, or a caller racing the sweep)
    must settle EXACTLY ONCE: one bill, one saved transcript, one non-404
    response. Before the atomic claim, threads both read status='active' and
    both settled -> double bill + duplicate transcript.

    The race is between the status read (_get_session sees 'active') and the
    settlement claim. We gate every thread on a barrier immediately AFTER its
    read so all N have observed 'active' before any proceeds to the claim —
    forcing the exact interleaving a non-atomic read-then-write mis-handles,
    with no reliance on sleep timing.
    """
    import threading

    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: None)
    sid = _start(redis)["session_id"]
    # 4 min old — off any block boundary (3 or 5 min) so the seconds elapsing
    # during the race can't add a block and mask a double-bill.
    redis.hset(vapi._session_key(sid), "started_at", str(time.time() - 4 * 60))
    vapi._append_turn(sid, {"role": "user", "start": 1, "end": 1, "text": "hi"})
    vapi._append_turn(sid, {"role": "assistant", "start": 2, "end": 2, "text": "hello"})

    bill_count = {"n": 0}
    save_count = {"n": 0}
    count_lock = threading.Lock()

    import app.services.user_service as us
    import app.services.voice_agent_service as va

    def _bill(uid, amount=None, **k):
        with count_lock:
            bill_count["n"] += 1

    def _save(**k):
        with count_lock:
            save_count["n"] += 1

    monkeypatch.setattr(us, "consume_transcription_credit", _bill)
    monkeypatch.setattr(va, "save_voice_ai_transcript", _save)

    N = 8
    # Barrier with a timeout so a bug (a thread that never reaches the read)
    # surfaces as a failing test, never a hung suite. Only the concurrent
    # firing goes through the gated read; the final cleanup assertion uses the
    # real _get_session (restored below).
    read_barrier = threading.Barrier(N, timeout=10)
    real_get_session = vapi._get_session

    def _gated_get_session(session_id):
        s = real_get_session(session_id)
        try:
            read_barrier.wait()
        except threading.BrokenBarrierError:
            pass  # timed out — let the call proceed; the assertions will catch it
        return s

    monkeypatch.setattr(vapi, "_get_session", _gated_get_session)

    results = []
    results_lock = threading.Lock()

    def _fire():
        try:
            r = vapi.end_session(sid, "user-1")
            with results_lock:
                results.append(("ok", r))
        except vapi.VoiceApiError as e:
            with results_lock:
                results.append(("err", e.status_code))
        except Exception as e:  # never let a thread die silently and hang the barrier
            read_barrier.abort()
            with results_lock:
                results.append(("exc", repr(e)))

    threads = [threading.Thread(target=_fire) for _ in range(N)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    # Restore the real reader before any post-run assertion touches Redis.
    monkeypatch.setattr(vapi, "_get_session", real_get_session)

    oks = [r for kind, r in results if kind == "ok"]
    errs = [code for kind, code in results if kind == "err"]
    excs = [e for kind, e in results if kind == "exc"]

    assert not excs, f"unexpected exceptions in settlement: {excs}"
    # Exactly one settlement, everyone else 404 — no double-bill, no dup save.
    assert bill_count["n"] == 1, f"billed {bill_count['n']} times (expected 1)"
    assert save_count["n"] == 1, f"saved {save_count['n']} times (expected 1)"
    assert len(oks) == 1, f"{len(oks)} settlements returned 200 (expected 1)"
    assert oks[0]["transcript_saved"] is True
    # 4-min session => 2 blocks x 2 = 4 credits at the 3-min block (was 1 block
    # = 2 at 5-min). The POINT here is that it is billed ONCE whatever the
    # rate, so derive it rather than hardcoding.
    assert oks[0]["credits_used"] == (
        math.ceil(4 / settings.VOICE_AGENT_BLOCK_MINUTES)
        * settings.VOICE_AGENT_CREDITS_PER_BLOCK
    )
    assert all(code == 404 for code in errs), f"non-404 losers: {errs}"
    assert len(errs) == N - 1

    # Session is fully cleaned up afterward (no lingering phantom key).
    assert real_get_session(sid) is None


def test_sequential_double_end_still_404s(redis, monkeypatch):
    """Regression: the pre-existing sequential-safe behavior is unchanged —
    the second /end returns 404 (the concurrent fix must not break this)."""
    monkeypatch.setattr(vapi, "_get_active_voice_profile_id", lambda uid: None)
    sid = _start(redis)["session_id"]
    vapi._append_turn(sid, {"role": "user", "start": 1, "end": 1, "text": "hi"})

    import app.services.user_service as us
    import app.services.voice_agent_service as va
    monkeypatch.setattr(us, "consume_transcription_credit", lambda uid, amount=None, **k: None)
    monkeypatch.setattr(va, "save_voice_ai_transcript", lambda **k: None)

    first = vapi.end_session(sid, "user-1")
    assert first["transcript_saved"] is True
    with pytest.raises(vapi.VoiceApiError) as ei:
        vapi.end_session(sid, "user-1")
    assert ei.value.status_code == 404
