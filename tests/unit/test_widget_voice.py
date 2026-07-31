"""Widget voice lane.

Voice is an ADDITION to text chat, never a replacement. Every refusal here must
be soft — the visitor keeps a working chat box, which needs none of the scarce
resources voice does. The tests are weighted toward that, and toward voice
being billed and capped separately from chat, since a spoken minute costs
several times a typed one.
"""
import asyncio

import pytest

import app.services.widget_service as ws
import app.services.voice_agent_service as va

WIDGET_ID = "11111111-1111-1111-1111-111111111111"
PROFILE_ID = "22222222-2222-2222-2222-222222222222"
OWNER_ID = "33333333-3333-3333-3333-333333333333"
ORIGIN = "https://mariadental.com"


def _config(**over):
    base = {
        "id": WIDGET_ID, "user_id": OWNER_ID, "profile_id": PROFILE_ID,
        "public_key": "wgt_live_abc", "enabled": True,
        "allowed_origins": [ORIGIN], "voice_enabled": True,
        "store_conversations": False, "daily_conversation_cap": 200,
        "voice_daily_cap": 20, "theme": {},
    }
    base.update(over)
    return base


@pytest.fixture
def env(monkeypatch, fake_redis):
    state = {"config": _config(), "credits": 100.0, "charged": [], "active_voice": 0,
             "saved": [], "stats": []}

    monkeypatch.setattr(ws.settings, "WIDGET_TOKEN_SECRET", "test-secret", raising=False)
    monkeypatch.setattr(ws.settings, "WIDGET_ENABLED", True, raising=False)
    monkeypatch.setattr(ws, "get_widget_by_id", lambda wid: state["config"], raising=False)
    monkeypatch.setattr(ws, "get_widget_by_public_key", lambda k: state["config"], raising=False)
    monkeypatch.setattr(ws, "_bump_stats", lambda *a, **k: state["stats"].append(k), raising=False)

    import app.services.user_service as us
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: state["credits"], raising=False)
    monkeypatch.setattr(
        us, "consume_transcription_credit",
        lambda uid, amount=0: state["charged"].append((uid, amount)), raising=False,
    )
    monkeypatch.setattr(va, "get_active_voice_count", lambda: state["active_voice"], raising=False)
    return state


def _session(env):
    """A live chat session + its token, as the widget would have."""
    token, visitor_id = ws.mint_visitor_token(WIDGET_ID, ORIGIN)
    ws.get_redis_client().hset(f"{ws.SESSION_PREFIX}{visitor_id}", mapping={
        "widget_id": WIDGET_ID, "owner_id": OWNER_ID, "profile_id": PROFILE_ID,
        "started_at": "0", "last_seen": "0", "messages": "1", "billed": "1",
        "origin": ORIGIN,
    })
    return token, visitor_id


# ── Capacity is answered before the button is drawn ───────────────────────

def test_voice_off_reports_off(env):
    env["config"]["voice_enabled"] = False
    assert ws.voice_capacity(env["config"]) == {"available": False, "reason": "off"}


def test_voice_available_when_enabled_and_quiet(env):
    assert ws.voice_capacity(env["config"])["available"] is True


def test_voice_daily_cap_blocks(env, fake_redis):
    fake_redis.set(ws._voice_daily_key(WIDGET_ID), 20)
    assert ws.voice_capacity(env["config"]) == {"available": False, "reason": "daily_cap"}


def test_platform_capacity_blocks(env, monkeypatch):
    """Widget visitors must not starve paying users of the shared AssemblyAI pool."""
    env["active_voice"] = ws.settings.MAX_VOICE_SESSIONS
    assert ws.voice_capacity(env["config"]) == {"available": False, "reason": "busy"}


def test_zero_cap_means_unlimited_not_blocked(env, fake_redis):
    """0 reads as 'no ceiling', matching how the field is presented."""
    env["config"]["voice_daily_cap"] = 0
    fake_redis.set(ws._voice_daily_key(WIDGET_ID), 999)
    assert ws.voice_capacity(env["config"])["available"] is True


# ── Admission re-checks everything ────────────────────────────────────────

def test_admission_happy_path(env):
    token, visitor_id = _session(env)
    admitted = ws.start_voice_session(token, ORIGIN)
    assert admitted["visitor_id"] == visitor_id
    assert admitted["owner_id"] == OWNER_ID


def test_admission_rejects_forged_token(env):
    with pytest.raises(ws.WidgetError) as e:
        ws.start_voice_session("not.a.token", ORIGIN)
    assert e.value.status_code == 401


def test_admission_rejects_replay_from_another_site(env):
    token, _ = _session(env)
    with pytest.raises(ws.WidgetError) as e:
        ws.start_voice_session(token, "https://evil.com")
    assert e.value.code == "origin_mismatch"


def test_admission_rechecks_voice_switched_off_since_the_panel_opened(env):
    """The owner may have changed things in the minutes since the chat started,
    so nothing is trusted from the token alone."""
    token, _ = _session(env)
    env["config"]["voice_enabled"] = False
    with pytest.raises(ws.WidgetError) as e:
        ws.start_voice_session(token, ORIGIN)
    assert e.value.code == "voice_off"


def test_admission_rechecks_owner_credits(env):
    token, _ = _session(env)
    env["credits"] = 0.0
    with pytest.raises(ws.WidgetError) as e:
        ws.start_voice_session(token, ORIGIN)
    assert e.value.code == "owner_no_credits"


def test_admission_refusals_point_back_at_typing(env):
    """Voice failing must never read as the assistant being broken."""
    token, _ = _session(env)
    env["config"]["voice_enabled"] = False
    with pytest.raises(ws.WidgetError) as e:
        ws.start_voice_session(token, ORIGIN)
    assert "keep typing" in str(e.value).lower()


# ── Billing is the voice rate, not the chat rate ──────────────────────────

def test_billed_at_the_voice_rate_per_started_block(env):
    turns = [{"role": "user", "text": "hi"}, {"role": "assistant", "text": "hello"}]
    credits = ws.finish_voice_session(WIDGET_ID, OWNER_ID, turns, duration_seconds=61)
    # 61s = two started 5-minute blocks? No — one. ceil(1.017/5) == 1.
    assert credits == float(ws.settings.VOICE_AGENT_CREDITS_PER_BLOCK)
    assert env["charged"] == [(OWNER_ID, credits)]


def test_longer_call_bills_more_blocks(env):
    """A 7-minute call spans multiple STARTED blocks: 3 at the 3-min block
    (2026-07-31), 2 at the old 5-min one. Derived from config so a rate change
    reprices the test with the product instead of failing it."""
    import math
    turns = [{"role": "user", "text": "hi"}]
    credits = ws.finish_voice_session(WIDGET_ID, OWNER_ID, turns, duration_seconds=7 * 60)
    blocks = math.ceil(7 / max(1, ws.settings.VOICE_AGENT_BLOCK_MINUTES))
    assert blocks >= 2, "7 min must span more than one block at any sane rate"
    assert credits == blocks * float(ws.settings.VOICE_AGENT_CREDITS_PER_BLOCK)


def test_voice_costs_more_than_a_text_chat(env):
    """The whole reason voice has its own cap."""
    turns = [{"role": "user", "text": "hi"}]
    voice = ws.finish_voice_session(WIDGET_ID, OWNER_ID, turns, duration_seconds=60)
    assert voice > ws.settings.WIDGET_CHAT_CREDITS_PER_SESSION


def test_empty_voice_session_costs_nothing(env):
    """Someone who opens the mic and says nothing must not be charged."""
    credits = ws.finish_voice_session(
        WIDGET_ID, OWNER_ID, [{"role": "assistant", "text": "greeting"}], 45
    )
    assert credits == 0.0
    assert env["charged"] == []
    assert ws.get_voice_daily_count(WIDGET_ID) == 0


def test_billing_increments_the_voice_counter_only(env):
    turns = [{"role": "user", "text": "hi"}]
    ws.finish_voice_session(WIDGET_ID, OWNER_ID, turns, 60)
    assert ws.get_voice_daily_count(WIDGET_ID) == 1
    # The chat cap is a separate budget and must be untouched.
    assert ws.get_daily_count(WIDGET_ID) == 0


def test_voice_and_chat_caps_are_independent(env, fake_redis):
    """A busy voice day must not silently shut off text chat."""
    fake_redis.set(ws._voice_daily_key(WIDGET_ID), 20)
    assert ws.voice_capacity(env["config"])["available"] is False
    assert ws.get_daily_count(WIDGET_ID) < env["config"]["daily_conversation_cap"]


# ── Session response drives the button ────────────────────────────────────

def test_session_reports_voice_availability_not_just_the_flag(env, monkeypatch):
    """voice_available must reflect real capacity, not merely the toggle —
    otherwise the widget draws a button that fails on click."""
    import app.services.access_control as ac
    monkeypatch.setattr(ac, "can_access", lambda p, s: True, raising=False)
    import app.services.user_service as us
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"subscription_tier": "pro"}, raising=False)
    monkeypatch.setattr(ws, "_greeting_for", lambda pid: "Hi!", raising=False)

    out = ws.start_session("wgt_live_abc", ORIGIN)
    assert out["voice_available"] is True

    env["active_voice"] = ws.settings.MAX_VOICE_SESSIONS
    out = ws.start_session("wgt_live_abc", ORIGIN)
    assert out["voice_available"] is False


def test_update_whitelist_accepts_voice_cap(env, monkeypatch):
    captured = {}

    class _Q:
        def update(self, patch):
            captured.update(patch)
            return self

        def eq(self, *a, **k):
            return self

        def select(self, *a, **k):
            return self

        def limit(self, *a, **k):
            return self

        def execute(self):
            class R:
                data = [_config()]
            return R()

    class _SB:
        def from_(self, name):
            return _Q()

    import app.services.supabase_client as sbc
    monkeypatch.setattr(sbc, "get_supabase_client", lambda: _SB(), raising=False)

    ws.update_widget(OWNER_ID, WIDGET_ID, {"voice_daily_cap": 5, "user_id": "someone-else"})
    assert captured["voice_daily_cap"] == 5
    assert "user_id" not in captured
