"""In-app text chat — the Chat tab on Voice/Chat AI.

A real, billed conversation rather than a free trial run. The load-bearing
properties are that it bills exactly once, never bills someone who said
nothing, and cannot be driven with someone else's session id.
"""
import asyncio

import pytest

import app.services.inapp_chat_service as chat
import app.services.voice_agent_service as va

USER = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"
PROFILE = "33333333-3333-3333-3333-333333333333"


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def env(monkeypatch, fake_redis):
    state = {"credits": 100.0, "charged": [], "reply": "We're open 9 to 5.", "saved": []}
    monkeypatch.setattr('app.services.assistant_ownership.require_owned_assistant',lambda uid,pid: {'id':pid})

    monkeypatch.setattr(chat, "_greeting_for", lambda pid: "Hi, Maria Dental here.", raising=False)
    monkeypatch.setattr(chat.private_chat_usage,'require_available',lambda *args: {'remaining':50})
    billed=set()
    def charge(uid,sid):
        if sid in billed:return 0.0
        billed.add(sid);state['charged'].append((uid,1.0));return 1.0
    monkeypatch.setattr(chat.private_chat_usage,'charge',charge)

    import app.services.user_service as us
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: state["credits"], raising=False)
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"full_name": "Ana",'subscription_tier':'pro'}, raising=False)
    monkeypatch.setattr(
        us, "consume_transcription_credit",
        lambda uid, amount=0: state["charged"].append((uid, amount)), raising=False,
    )

    async def _reply(text, history, persona, user_name="", channel="voice", **kw):
        state["last_channel"] = channel
        state["last_history"] = list(history)
        state["last_tool_context"] = kw.get("tool_context")
        return state["reply"]

    async def _persona(profile_id, max_chars=None):
        return "Maria Dental. Open 9-5."

    monkeypatch.setattr(va, "generate_reply", _reply, raising=False)
    monkeypatch.setattr(va, "get_persona", _persona, raising=False)
    monkeypatch.setattr(
        va, "save_voice_ai_transcript",
        lambda **kw: state["saved"].append(kw) or "id", raising=False,
    )
    return state


def _start(env):
    return _run(chat.start_session(USER, PROFILE))["session_id"]


# ── Session ───────────────────────────────────────────────────────────────

def test_start_returns_the_profile_greeting_and_rate(env):
    out = _run(chat.start_session(USER, PROFILE))
    assert out["greeting"] == "Hi, Maria Dental here."
    assert out["credits_per_conversation"] == chat.settings.CHAT_CREDITS_PER_SESSION


def test_greeting_is_seeded_so_it_is_not_repeated(env):
    """The UI shows the greeting immediately; without seeding it the model
    believes it has not spoken and greets again on its first real reply."""
    sid = _start(env)
    assert chat._history(sid) == [{"role": "assistant", "text": "Hi, Maria Dental here."}]


def test_turn_uses_the_chat_channel_and_tools(env):
    sid = _start(env)
    out = _run(chat.run_turn(USER, sid, "What time do you open?"))
    assert out["reply"] == env["reply"]
    assert env["last_channel"] == va.CHAT_CHANNEL
    ctx = env["last_tool_context"]
    assert ctx is not None and ctx.user_id == USER


# ── Billing ───────────────────────────────────────────────────────────────

def test_billed_once_per_conversation(env):
    sid = _start(env)
    for msg in ("one", "two", "three"):
        _run(chat.run_turn(USER, sid, msg))
    assert env["charged"] == [(USER, chat.settings.CHAT_CREDITS_PER_SESSION)]


def test_opening_a_chat_and_saying_nothing_is_free(env):
    _start(env)
    assert env["charged"] == []


def test_separate_conversations_bill_separately(env):
    for _ in range(3):
        _run(chat.run_turn(USER, _start(env), "hello"))
    assert len(env["charged"]) == 3


def test_refuses_when_out_of_credits(env):
    env["credits"] = 0.0
    sid = _start(env)
    with pytest.raises(chat.ChatError) as e:
        _run(chat.run_turn(USER, sid, "hello"))
    assert e.value.status_code == 402


# ── Ownership ─────────────────────────────────────────────────────────────

def test_another_account_cannot_drive_the_session(env):
    """A session id alone must not let one account talk on another's credits."""
    sid = _start(env)
    with pytest.raises(chat.ChatError) as e:
        _run(chat.run_turn(OTHER, sid, "hello"))
    assert e.value.status_code == 404
    assert env["charged"] == []


def test_unknown_session_is_rejected(env):
    with pytest.raises(chat.ChatError) as e:
        _run(chat.run_turn(USER, "no-such-session", "hello"))
    assert e.value.status_code == 404


# ── Validation ────────────────────────────────────────────────────────────

def test_rejects_empty_and_oversized_messages(env):
    sid = _start(env)
    with pytest.raises(chat.ChatError):
        _run(chat.run_turn(USER, sid, "   "))
    with pytest.raises(chat.ChatError) as e:
        _run(chat.run_turn(USER, sid, "x" * (chat.MAX_MESSAGE_CHARS + 1)))
    assert e.value.status_code == 413


# ── Ending ────────────────────────────────────────────────────────────────

def test_end_saves_a_transcript_and_clears_redis(env, fake_redis):
    sid = _start(env)
    _run(chat.run_turn(USER, sid, "hello"))
    out = chat.end_session(sid, USER)
    assert out == {"ended": True, "saved": True}

    saved = env["saved"][0]
    assert saved["user_id"] == USER
    # Its own title so a typed conversation is tellable from a spoken one.
    assert saved["title_prefix"] == "Chat AI"
    assert [t["role"] for t in saved["turns"]] == ["assistant", "user", "assistant"]

    assert not fake_redis.exists(chat._skey(sid))
    assert not fake_redis.exists(chat._hkey(sid))


def test_end_saves_nothing_when_the_user_never_spoke(env):
    sid = _start(env)
    assert chat.end_session(sid, USER) == {"ended": True, "saved": False}
    assert env["saved"] == []


def test_end_is_owner_scoped(env):
    sid = _start(env)
    _run(chat.run_turn(USER, sid, "hello"))
    assert chat.end_session(sid, OTHER) == {"ended": False}
    assert env["saved"] == []


def test_sweep_finalises_only_idle_sessions(env, fake_redis):
    import time
    sid = _start(env)
    _run(chat.run_turn(USER, sid, "hello"))

    assert chat.sweep_stale_chat_sessions() == 0     # fresh — left alone

    fake_redis.hset(chat._skey(sid), "last_seen", str(time.time() - chat.STALE_GRACE_SEC - 10))
    assert chat.sweep_stale_chat_sessions() == 1
    assert env["saved"], "the sweep must persist what it finalises"


def test_failed_generation_uses_no_allowance_or_credits(env):
    sid = _start(env)
    env['reply']=''
    with pytest.raises(chat.ChatError):_run(chat.run_turn(USER,sid,'hello'))
    assert not env['charged']
    assert not any(t['role']=='user' for t in chat._history(sid))


def test_billing_failure_withholds_reply_and_allows_retry(env,monkeypatch):
    sid=_start(env)
    charge=chat.private_chat_usage.charge
    def unavailable(*args):
        raise chat.private_chat_usage.ChatUsageError('usage_unavailable','Retry',503)
    monkeypatch.setattr(chat.private_chat_usage,'charge',unavailable)
    with pytest.raises(chat.private_chat_usage.ChatUsageError):_run(chat.run_turn(USER,sid,'hello'))
    assert not any(t['role']=='user' for t in chat._history(sid))
    assert chat._load(sid)['billed']=='0'
    monkeypatch.setattr(chat.private_chat_usage,'charge',charge)
    assert _run(chat.run_turn(USER,sid,'hello'))['credits_charged']==1
    assert len(env['charged'])==1
