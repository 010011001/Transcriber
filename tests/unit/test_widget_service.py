"""Unit tests for the embeddable support widget (Web Assistant).

These endpoints are reachable by ANYONE on the internet with no account, so the
tests here are weighted toward the things that stop an open door from draining a
customer's credits: token forgery, origin spoofing, rate limits, the daily cap,
and — most of all — that a conversation is billed exactly once.
"""
import asyncio
import time

import pytest

import app.services.widget_service as ws
import app.services.voice_agent_service as va


def _run(coro):
    return asyncio.run(coro)


WIDGET_ID = "11111111-1111-1111-1111-111111111111"
PROFILE_ID = "22222222-2222-2222-2222-222222222222"
OWNER_ID = "33333333-3333-3333-3333-333333333333"
ORIGIN = "https://mariadental.com"


def _config(**over):
    base = {
        "id": WIDGET_ID,
        "user_id": OWNER_ID,
        "profile_id": PROFILE_ID,
        "public_key": "wgt_live_abc",
        "enabled": True,
        "allowed_origins": [ORIGIN],
        "voice_enabled": False,
        "store_conversations": False,
        "daily_conversation_cap": 200,
        "theme": {},
    }
    base.update(over)
    return base


class _FakeQuery:
    """Chainable stand-in for the supabase query builder."""

    def __init__(self, rows):
        self._rows = rows

    def select(self, *_a, **_k):
        return self

    def eq(self, *_a, **_k):
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, *_a, **_k):
        return self

    def insert(self, row):
        self._rows = [row]
        return self

    def update(self, patch):
        merged = dict(self._rows[0]) if self._rows else {}
        merged.update(patch)
        self._rows = [merged]
        return self

    def delete(self):
        self._rows = []
        return self

    def execute(self):
        class R:
            data = self._rows
        return R()


class _FakeSupabase:
    def __init__(self, tables):
        self.tables = tables

    def from_(self, name):
        return _FakeQuery(list(self.tables.get(name, [])))


@pytest.fixture
def widget_env(monkeypatch, fake_redis):
    """Wire up Redis, Supabase, billing and the LLM with controllable fakes."""
    monkeypatch.setattr(ws.settings, "WIDGET_TOKEN_SECRET", "test-secret-key", raising=False)
    monkeypatch.setattr(ws.settings, "WIDGET_ENABLED", True, raising=False)

    state = {
        "config": _config(),
        "credits": 100.0,
        "charged": [],
        "tier": "pro",
        "reply": "We're open 9 to 5, Monday to Friday.",
        "saved": [],
    }

    fake_sb = _FakeSupabase({
        "widget_configs": [state["config"]],
        "assistant_knowledge": [{"content": "Hi, Maria Dental here."}],
        "widget_daily_stats": [],
    })
    # from_() must reflect LIVE state, so rebuild the table each call.
    monkeypatch.setattr(
        fake_sb, "from_",
        lambda name: _FakeQuery(
            [state["config"]] if name == "widget_configs"
            else ([{"content": "Hi, Maria Dental here."}] if name == "assistant_knowledge" else [])
        ),
    )

    import app.services.supabase_client as sbc
    monkeypatch.setattr(sbc, "get_supabase_client", lambda: fake_sb, raising=False)

    # rate_limit_service binds get_redis_client by NAME at import time, so the
    # shared fake_redis fixture does not reach it and check_rate_limit silently
    # fails OPEN — which makes the rate-limit test pass alone and fail in a full
    # suite run, depending on what set the redis singleton first.
    import app.services.rate_limit_service as rl
    monkeypatch.setattr(rl, "get_redis_client", lambda: fake_redis, raising=False)

    import app.services.user_service as us
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"subscription_tier": state["tier"]}, raising=False)
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: state["credits"], raising=False)
    monkeypatch.setattr(
        us, "consume_transcription_credit",
        lambda uid, amount=0: state["charged"].append((uid, amount)),
        raising=False,
    )

    async def _fake_reply(text, history, persona, user_name="", channel="voice", **kw):
        state["last_channel"] = channel
        state["last_persona"] = persona
        state["last_tool_context"] = kw.get("tool_context")
        return state["reply"]

    monkeypatch.setattr(va, "generate_reply", _fake_reply, raising=False)

    async def _fake_persona(profile_id, max_chars=None):
        state["persona_budget"] = max_chars
        return "Maria Dental. Open 9-5."

    monkeypatch.setattr(va, "get_persona", _fake_persona, raising=False)
    monkeypatch.setattr(
        va, "save_voice_ai_transcript",
        lambda **kw: state["saved"].append(kw) or "saved-id",
        raising=False,
    )
    return state


# ── Visitor token ─────────────────────────────────────────────────────────

def test_token_roundtrip(widget_env):
    token, visitor_id = ws.mint_visitor_token(WIDGET_ID, ORIGIN)
    payload = ws.verify_visitor_token(token)
    assert payload["w"] == WIDGET_ID
    assert payload["v"] == visitor_id
    assert payload["o"] == ORIGIN


def test_token_rejects_tampering(widget_env):
    token, _ = ws.mint_visitor_token(WIDGET_ID, ORIGIN)
    raw, sig = token.split(".", 1)
    # Re-sign is impossible without the secret; flipping the payload must fail.
    forged = ws._b64e(b'{"exp":9999999999,"o":"","v":"x","w":"other-widget"}') + "." + sig
    assert ws.verify_visitor_token(forged) is None


def test_token_rejects_expired(widget_env, monkeypatch):
    monkeypatch.setattr(ws.settings, "WIDGET_SESSION_TTL_SEC", -1, raising=False)
    token, _ = ws.mint_visitor_token(WIDGET_ID, ORIGIN)
    assert ws.verify_visitor_token(token) is None


def test_token_fails_closed_without_secret(widget_env, monkeypatch):
    """No signing key must NOT degrade to unsigned tokens — anyone could then
    mint a session for any widget and spend that owner's credits."""
    monkeypatch.setattr(ws.settings, "WIDGET_TOKEN_SECRET", "", raising=False)
    with pytest.raises(ws.WidgetError) as e:
        ws.mint_visitor_token(WIDGET_ID, ORIGIN)
    assert e.value.status_code == 503


# ── Origin allowlist ──────────────────────────────────────────────────────

def test_origin_allowed_exact_match(widget_env):
    assert ws.origin_allowed(_config(), ORIGIN)
    assert ws.origin_allowed(_config(), ORIGIN + "/")
    assert ws.origin_allowed(_config(), ORIGIN.upper())


def test_origin_rejects_other_sites(widget_env):
    assert not ws.origin_allowed(_config(), "https://evil.com")
    assert not ws.origin_allowed(_config(), "https://mariadental.com.evil.com")


def test_empty_allowlist_allows_nothing(widget_env):
    """A brand-new widget must not work everywhere — otherwise a stranger can
    paste the snippet on their own site and bill this owner."""
    assert not ws.origin_allowed(_config(allowed_origins=[]), ORIGIN)


# ── start_session ─────────────────────────────────────────────────────────

def test_start_session_happy_path(widget_env):
    out = ws.start_session("wgt_live_abc", ORIGIN)
    assert ws.verify_visitor_token(out["token"])["w"] == WIDGET_ID
    assert out["greeting"] == "Hi, Maria Dental here."
    assert out["stores_conversations"] is False


def test_start_session_rejects_wrong_origin(widget_env):
    with pytest.raises(ws.WidgetError) as e:
        ws.start_session("wgt_live_abc", "https://evil.com")
    assert e.value.status_code == 403


def test_start_session_rejects_disabled_widget(widget_env):
    widget_env["config"]["enabled"] = False
    with pytest.raises(ws.WidgetError) as e:
        ws.start_session("wgt_live_abc", ORIGIN)
    assert e.value.status_code == 404


def test_start_session_rejects_lapsed_owner(widget_env):
    """A widget must go down when the customer stops paying for Pro."""
    widget_env["tier"] = "free"
    with pytest.raises(ws.WidgetError) as e:
        ws.start_session("wgt_live_abc", ORIGIN)
    assert e.value.code == "owner_not_entitled"


def test_start_session_rejects_when_owner_out_of_credits(widget_env):
    widget_env["credits"] = 0.0
    with pytest.raises(ws.WidgetError) as e:
        ws.start_session("wgt_live_abc", ORIGIN)
    assert e.value.status_code == 402


def test_start_session_rejects_at_daily_cap(widget_env, fake_redis):
    widget_env["config"]["daily_conversation_cap"] = 2
    fake_redis.set(ws._daily_key(WIDGET_ID), 2)
    with pytest.raises(ws.WidgetError) as e:
        ws.start_session("wgt_live_abc", ORIGIN)
    assert e.value.code == "daily_cap_reached"


# ── Chat turns ────────────────────────────────────────────────────────────

def _open(widget_env):
    return ws.start_session("wgt_live_abc", ORIGIN)["token"]


def test_chat_turn_replies_and_uses_chat_channel(widget_env):
    token = _open(widget_env)
    out = _run(ws.run_chat_turn(token, "What time do you open?", ORIGIN))
    assert out["reply"] == widget_env["reply"]
    assert widget_env["last_channel"] == va.CHAT_CHANNEL
    # The widget gets the LARGE knowledge budget, not the in-app default.
    assert widget_env["persona_budget"] == ws.settings.WIDGET_PERSONA_MAX_CHARS


def test_chat_turn_rejects_forged_token(widget_env):
    with pytest.raises(ws.WidgetError) as e:
        _run(ws.run_chat_turn("not.a.token", "hi", ORIGIN))
    assert e.value.status_code == 401


def test_chat_turn_rejects_token_replayed_from_another_site(widget_env):
    """A token lifted from the customer's page must not work elsewhere."""
    token = _open(widget_env)
    with pytest.raises(ws.WidgetError) as e:
        _run(ws.run_chat_turn(token, "hi", "https://evil.com"))
    assert e.value.code == "origin_mismatch"


def test_chat_turn_rejects_oversized_message(widget_env):
    token = _open(widget_env)
    huge = "x" * (ws.settings.WIDGET_MAX_MESSAGE_CHARS + 1)
    with pytest.raises(ws.WidgetError) as e:
        _run(ws.run_chat_turn(token, huge, ORIGIN))
    assert e.value.status_code == 413


def test_chat_turn_enforces_per_session_message_cap(widget_env, monkeypatch):
    monkeypatch.setattr(ws.settings, "WIDGET_MAX_MESSAGES_PER_SESSION", 2, raising=False)
    token = _open(widget_env)
    _run(ws.run_chat_turn(token, "one", ORIGIN))
    _run(ws.run_chat_turn(token, "two", ORIGIN))
    with pytest.raises(ws.WidgetError) as e:
        _run(ws.run_chat_turn(token, "three", ORIGIN))
    assert e.value.code == "session_message_cap"


def test_chat_turn_enforces_per_visitor_rate_limit(widget_env, monkeypatch):
    monkeypatch.setattr(ws.settings, "WIDGET_MSGS_PER_MIN", 1, raising=False)
    token = _open(widget_env)
    _run(ws.run_chat_turn(token, "one", ORIGIN))
    with pytest.raises(ws.WidgetError) as e:
        _run(ws.run_chat_turn(token, "two", ORIGIN))
    assert e.value.code == "rate_limited"


def test_greeting_is_seeded_so_it_is_not_repeated(widget_env):
    """The widget renders the greeting on open, so the model must SEE it as
    already said. Otherwise its first real reply opens with the greeting again
    and the visitor gets it twice — which is what shipped on 2026-07-27."""
    token = _open(widget_env)
    visitor_id = ws.verify_visitor_token(token)["v"]
    history = ws._load_history(visitor_id)
    assert history == [{"role": "assistant", "text": "Hi, Maria Dental here."}]


def test_seeded_greeting_reaches_the_model(widget_env):
    captured = {}

    async def _capture(text, history, persona, user_name="", channel="voice", **kw):
        captured["history"] = list(history)
        return widget_env["reply"]

    import app.services.voice_agent_service as _va
    original = _va.generate_reply
    _va.generate_reply = _capture
    try:
        token = _open(widget_env)
        _run(ws.run_chat_turn(token, "hi", ORIGIN))
    finally:
        _va.generate_reply = original

    assert captured["history"][0]["role"] == "assistant"
    assert "Maria Dental" in captured["history"][0]["text"]


def test_seeded_greeting_does_not_count_as_a_user_message(widget_env):
    """It must not eat the per-session message budget or trigger billing."""
    token = _open(widget_env)
    assert widget_env["charged"] == []
    out = _run(ws.run_chat_turn(token, "hello", ORIGIN))
    assert out["messages_remaining"] == ws.settings.WIDGET_MAX_MESSAGES_PER_SESSION - 1
    assert len(widget_env["charged"]) == 1


def test_history_carries_between_turns(widget_env):
    token = _open(widget_env)
    _run(ws.run_chat_turn(token, "first question", ORIGIN))
    visitor_id = ws.verify_visitor_token(token)["v"]
    history = ws._load_history(visitor_id)
    # The seeded greeting leads, then the exchange.
    assert [t["role"] for t in history] == ["assistant", "user", "assistant"]
    assert history[1]["text"] == "first question"


# ── Billing (the load-bearing behaviour) ──────────────────────────────────

def test_conversation_is_billed_exactly_once(widget_env):
    token = _open(widget_env)
    _run(ws.run_chat_turn(token, "one", ORIGIN))
    _run(ws.run_chat_turn(token, "two", ORIGIN))
    _run(ws.run_chat_turn(token, "three", ORIGIN))
    assert len(widget_env["charged"]) == 1
    assert widget_env["charged"][0] == (OWNER_ID, ws.settings.WIDGET_CHAT_CREDITS_PER_SESSION)


def test_opened_but_unused_widget_costs_nothing(widget_env):
    """Charging on open would bill every bounce; the credit is taken on the
    first assistant reply, matching the voice paths' empty-session guard."""
    _open(widget_env)
    assert widget_env["charged"] == []
    assert ws.get_daily_count(WIDGET_ID) == 0


def test_billing_increments_the_daily_counter(widget_env):
    token = _open(widget_env)
    _run(ws.run_chat_turn(token, "hello", ORIGIN))
    assert ws.get_daily_count(WIDGET_ID) == 1


def test_separate_conversations_bill_separately(widget_env):
    for _ in range(3):
        token = _open(widget_env)
        _run(ws.run_chat_turn(token, "hello", ORIGIN))
    assert len(widget_env["charged"]) == 3
    assert ws.get_daily_count(WIDGET_ID) == 3


def test_daily_cap_blocks_the_first_reply_not_just_the_open(widget_env, fake_redis):
    """The cap must hold even for a session opened before the cap was reached."""
    widget_env["config"]["daily_conversation_cap"] = 1
    token = _open(widget_env)
    fake_redis.set(ws._daily_key(WIDGET_ID), 1)
    with pytest.raises(ws.WidgetError) as e:
        _run(ws.run_chat_turn(token, "hello", ORIGIN))
    assert e.value.code == "daily_cap_reached"


# ── Storage (owner-controlled) ────────────────────────────────────────────

def test_conversation_is_not_stored_by_default(widget_env):
    token = _open(widget_env)
    _run(ws.run_chat_turn(token, "hello", ORIGIN))
    visitor_id = ws.verify_visitor_token(token)["v"]
    result = ws.close_session(visitor_id)
    assert result["stored"] is False
    assert widget_env["saved"] == []


def test_conversation_is_stored_when_owner_opts_in(widget_env):
    widget_env["config"]["store_conversations"] = True
    token = _open(widget_env)
    _run(ws.run_chat_turn(token, "hello", ORIGIN))
    visitor_id = ws.verify_visitor_token(token)["v"]
    result = ws.close_session(visitor_id)
    assert result["stored"] is True
    assert widget_env["saved"][0]["user_id"] == OWNER_ID
    # The greeting is part of what the visitor actually saw, so a stored
    # transcript that omitted it would not match their experience.
    assert [t["role"] for t in widget_env["saved"][0]["turns"]] == [
        "assistant", "user", "assistant",
    ]


def test_close_deletes_all_traces(widget_env, fake_redis):
    token = _open(widget_env)
    _run(ws.run_chat_turn(token, "hello", ORIGIN))
    visitor_id = ws.verify_visitor_token(token)["v"]
    ws.close_session(visitor_id)
    assert not fake_redis.exists(f"{ws.SESSION_PREFIX}{visitor_id}")
    assert not fake_redis.exists(f"{ws.HISTORY_PREFIX}{visitor_id}")


def test_close_is_idempotent(widget_env):
    token = _open(widget_env)
    _run(ws.run_chat_turn(token, "hello", ORIGIN))
    visitor_id = ws.verify_visitor_token(token)["v"]
    assert ws.close_session(visitor_id)["closed"] is True
    assert ws.close_session(visitor_id)["closed"] is False


def test_sweep_closes_idle_sessions_only(widget_env, fake_redis):
    token = _open(widget_env)
    _run(ws.run_chat_turn(token, "hello", ORIGIN))
    visitor_id = ws.verify_visitor_token(token)["v"]

    assert ws.sweep_stale_widget_sessions() == 0  # fresh — left alone

    fake_redis.hset(f"{ws.SESSION_PREFIX}{visitor_id}", "last_seen",
                    str(time.time() - ws.STALE_GRACE_SEC - 10))
    assert ws.sweep_stale_widget_sessions() == 1
    assert not fake_redis.exists(f"{ws.SESSION_PREFIX}{visitor_id}")


# ── Unanswered detection ──────────────────────────────────────────────────

def test_unanswered_replies_are_recognised(widget_env):
    assert ws._looks_unanswered("I'm not sure about that, let me pass that on.")
    assert ws._looks_unanswered("I don't have that information.")
    assert not ws._looks_unanswered("We open at 9am on weekdays.")


# ── Owner config guards ───────────────────────────────────────────────────

def test_update_widget_ignores_non_whitelisted_fields(widget_env, monkeypatch):
    captured = {}

    class _Q(_FakeQuery):
        def update(self, patch):
            captured.update(patch)
            return super().update(patch)

    class _SB:
        def from_(self, name):
            return _Q([_config()])

    import app.services.supabase_client as sbc
    monkeypatch.setattr(sbc, "get_supabase_client", lambda: _SB(), raising=False)

    ws.update_widget(OWNER_ID, WIDGET_ID, {
        "enabled": False,
        "user_id": "someone-else",       # must be ignored
        "public_key": "wgt_live_hijack",  # must be ignored
        "daily_conversation_cap": 5,
    })
    assert captured["enabled"] is False
    assert captured["daily_conversation_cap"] == 5
    assert "user_id" not in captured
    assert "public_key" not in captured


def test_generated_public_keys_are_unique_and_prefixed(widget_env):
    keys = {ws.generate_public_key() for _ in range(50)}
    assert len(keys) == 50
    assert all(k.startswith("wgt_live_") for k in keys)


# ── Transcript separation + webhook ───────────────────────────────────────

def test_widget_chat_is_stored_as_its_own_source_type(widget_env, monkeypatch):
    """A website chat is a STRANGER talking to the assistant; the owner's own
    spoken sessions are a different event. Mixing them under 'voice_ai' made
    "what did my customers ask?" unanswerable at a glance."""
    captured = {}
    monkeypatch.setattr(
        va, "save_voice_ai_transcript",
        lambda **kw: captured.update(kw) or "id",
        raising=False,
    )
    widget_env["config"]["store_conversations"] = True
    token = _open(widget_env)
    _run(ws.run_chat_turn(token, "hello", ORIGIN))
    ws.close_session(ws.verify_visitor_token(token)["v"])

    assert captured["source_type"] == "widget_chat"
    assert captured["title_prefix"] == "Website chat"


# ── Owner preview ─────────────────────────────────────────────────────────

def test_preview_uses_the_same_persona_and_channel_as_a_real_visitor(widget_env):
    """A preview that behaved differently from the live widget would be worse
    than no preview — it would reassure about behaviour visitors never get."""
    out = _run(ws.run_preview_turn(OWNER_ID, WIDGET_ID, "What time do you open?"))
    assert out["reply"] == widget_env["reply"]
    assert widget_env["last_channel"] == va.CHAT_CHANNEL
    assert widget_env["persona_budget"] == ws.settings.WIDGET_PERSONA_MAX_CHARS


def test_preview_runs_tools_as_the_owner(widget_env):
    _run(ws.run_preview_turn(OWNER_ID, WIDGET_ID, "book me in"))
    ctx = widget_env["last_tool_context"]
    assert ctx is not None and ctx.user_id == OWNER_ID
    assert ctx.surface == "preview"


def test_preview_is_free_and_leaves_the_visitor_budget_alone(widget_env):
    """The daily cap is a budget for real visitors; testing your own
    configuration must not eat it, or spend credits."""
    _run(ws.run_preview_turn(OWNER_ID, WIDGET_ID, "hello"))
    assert widget_env["charged"] == []
    assert ws.get_daily_count(WIDGET_ID) == 0


def test_preview_rejects_someone_elses_widget(widget_env):
    with pytest.raises(ws.WidgetError) as e:
        _run(ws.run_preview_turn("not-the-owner", WIDGET_ID, "hello"))
    assert e.value.status_code == 404


def test_preview_rejects_empty_and_oversized_messages(widget_env):
    with pytest.raises(ws.WidgetError):
        _run(ws.run_preview_turn(OWNER_ID, WIDGET_ID, "   "))
    with pytest.raises(ws.WidgetError) as e:
        _run(ws.run_preview_turn(
            OWNER_ID, WIDGET_ID, "x" * (ws.settings.WIDGET_MAX_MESSAGE_CHARS + 1)
        ))
    assert e.value.status_code == 413


def test_preview_is_rate_limited(widget_env, monkeypatch):
    """Free and unmetered would make this a way to run the assistant forever."""
    monkeypatch.setattr(ws, "PREVIEW_MSGS_PER_HOUR", 2, raising=False)
    _run(ws.run_preview_turn(OWNER_ID, WIDGET_ID, "one"))
    _run(ws.run_preview_turn(OWNER_ID, WIDGET_ID, "two"))
    with pytest.raises(ws.WidgetError) as e:
        _run(ws.run_preview_turn(OWNER_ID, WIDGET_ID, "three"))
    assert e.value.code == "rate_limited"


def test_preview_history_is_trimmed_and_normalised(widget_env):
    """History comes from the client, so it is bounded and its roles are
    normalised rather than trusted as-is."""
    captured = {}

    async def _capture(text, history, persona, user_name="", channel="voice", **kw):
        captured["history"] = list(history)
        return "ok"

    original = va.generate_reply
    va.generate_reply = _capture
    try:
        long_history = [{"role": "agent", "text": f"m{i}"} for i in range(40)]
        _run(ws.run_preview_turn(OWNER_ID, WIDGET_ID, "now", long_history))
    finally:
        va.generate_reply = original

    assert len(captured["history"]) == ws.PREVIEW_MAX_HISTORY
    # 'agent' is normalised to 'assistant' so build_prompt reads it correctly.
    assert {t["role"] for t in captured["history"]} == {"assistant"}


def test_preview_drops_blank_history_entries(widget_env):
    captured = {}

    async def _capture(text, history, persona, user_name="", channel="voice", **kw):
        captured["history"] = list(history)
        return "ok"

    original = va.generate_reply
    va.generate_reply = _capture
    try:
        _run(ws.run_preview_turn(OWNER_ID, WIDGET_ID, "now", [
            {"role": "user", "text": "  "}, {"role": "user", "text": "real"},
        ]))
    finally:
        va.generate_reply = original
    assert captured["history"] == [{"role": "user", "text": "real"}]
