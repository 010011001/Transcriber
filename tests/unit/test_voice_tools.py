"""Tool-calling runtime (Phase 3).

The load-bearing property is that tools are an ENHANCEMENT, never a dependency:
every failure mode — no tools registered, a handler that throws, a model that
loops, a broken tool path — must still produce a reply. A conversation that dies
because a calendar was slow is worse than one that answers without checking it.
"""
import asyncio

import pytest

import app.services.voice_agent_service as va
from app.services.voice_tools import ToolContext, ToolSpec, registry
from app.services.voice_tools.registry import run_tool


def _run(coro):
    return asyncio.run(coro)


CTX = ToolContext(user_id="owner-1", timezone="Asia/Manila", channel="chat")


@pytest.fixture
def clean_registry(monkeypatch):
    """Isolate the module-level registry so tests don't leak into each other."""
    monkeypatch.setattr(registry, "_REGISTRY", {}, raising=False)
    return registry


def _spec(name="lookup", result="FREE — 2 PM is available.", **kw):
    return ToolSpec(
        name=name,
        description="Check something the assistant cannot know.",
        parameters={"type": "object", "properties": {}, "required": []},
        handler=kw.pop("handler", lambda a, c: result),
        **kw,
    )


class _FakeOP:
    """Scripted chat responses: each entry is one round's return value."""

    script = []
    seen = []

    def chat_with_tools(self, model, messages, tools=None, num_predict=200, temperature=0.6):
        _FakeOP.seen.append({"messages": list(messages), "tools": tools})
        return _FakeOP.script[len(_FakeOP.seen) - 1]


@pytest.fixture
def fake_llm(monkeypatch):
    _FakeOP.script, _FakeOP.seen = [], []
    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", _FakeOP, raising=False)
    monkeypatch.setattr(va.settings, "VOICE_TOOLS_ENABLED", True, raising=False)
    monkeypatch.setattr(va.settings, "VOICE_MAX_TOOL_ROUNDS", 2, raising=False)
    return _FakeOP


# ── run_tool never raises ─────────────────────────────────────────────────

def test_unknown_tool_returns_speakable_text(clean_registry):
    out = run_tool("does_not_exist", {}, CTX)
    assert "available" in out.lower()
    assert isinstance(out, str) and out


def test_handler_exception_becomes_speakable_text(clean_registry):
    def _boom(a, c):
        raise RuntimeError("upstream died")

    registry.register(_spec(handler=_boom))
    out = run_tool("lookup", {}, CTX)
    assert "couldn't check" in out.lower() or "could not" in out.lower()


def test_empty_result_is_not_returned_blank(clean_registry):
    registry.register(_spec(handler=lambda a, c: "   "))
    assert run_tool("lookup", {}, CTX).strip()


def test_context_is_not_overridable_by_arguments(clean_registry):
    """The model is repeating a stranger's words; it must never be able to name
    whose account a tool acts on."""
    seen = {}
    registry.register(_spec(handler=lambda a, c: seen.update(uid=c.user_id) or "ok"))
    run_tool("lookup", {"user_id": "victim", "owner_id": "victim"}, CTX)
    assert seen["uid"] == "owner-1"


# ── The loop ──────────────────────────────────────────────────────────────

def test_no_tool_call_returns_the_text(clean_registry, fake_llm):
    registry.register(_spec())
    fake_llm.script = [{"content": "We open at nine.", "tool_calls": []}]
    out = _run(va.generate_reply("when do you open?", [], "persona", "", "chat", CTX))
    assert out == "We open at nine."


def test_tool_result_is_fed_back_and_answered(clean_registry, fake_llm):
    registry.register(_spec(result="BUSY — 2 PM is taken. Nearest free: 3 PM."))
    fake_llm.script = [
        {"content": "", "tool_calls": [{"id": "1", "name": "lookup", "arguments": {}}]},
        {"content": "2 PM is taken, but 3 PM is free.", "tool_calls": []},
    ]
    out = _run(va.generate_reply("is 2pm free?", [], "persona", "", "chat", CTX))
    assert out == "2 PM is taken, but 3 PM is free."

    # The tool's own words must reach the model, since the string IS the answer.
    tool_msgs = [m for m in fake_llm.seen[1]["messages"] if m.get("role") == "tool"]
    assert tool_msgs and "Nearest free" in tool_msgs[0]["content"]


def test_round_cap_forces_prose_by_withholding_tools(clean_registry, fake_llm):
    """A model that can still see a tool will keep reaching for it. On the final
    round it is offered none, so it has to answer."""
    registry.register(_spec())
    fake_llm.script = [
        {"content": "", "tool_calls": [{"id": "1", "name": "lookup", "arguments": {}}]},
        {"content": "", "tool_calls": [{"id": "2", "name": "lookup", "arguments": {}}]},
        {"content": "I couldn't confirm that.", "tool_calls": []},
    ]
    out = _run(va.generate_reply("check", [], "p", "", "chat", CTX))
    assert out == "I couldn't confirm that."
    assert fake_llm.seen[-1]["tools"] is None       # withheld on the last round
    assert fake_llm.seen[0]["tools"]                # offered before that


def test_on_tool_start_fires_once_per_round(clean_registry, fake_llm):
    registry.register(_spec(speak_while_running="Let me check the calendar."))
    fake_llm.script = [
        {"content": "", "tool_calls": [{"id": "1", "name": "lookup", "arguments": {}}]},
        {"content": "Done.", "tool_calls": []},
    ]
    said = []

    async def _on_start(msg):
        said.append(msg)

    _run(va.generate_reply("check", [], "p", "", "chat", CTX, on_tool_start=_on_start))
    assert said == ["Let me check the calendar."]


def test_failing_tool_start_callback_does_not_break_the_turn(clean_registry, fake_llm):
    registry.register(_spec())
    fake_llm.script = [
        {"content": "", "tool_calls": [{"id": "1", "name": "lookup", "arguments": {}}]},
        {"content": "Still answered.", "tool_calls": []},
    ]

    async def _boom(msg):
        raise RuntimeError("tts died")

    out = _run(va.generate_reply("check", [], "p", "", "chat", CTX, on_tool_start=_boom))
    assert out == "Still answered."


def test_no_registered_tools_falls_back_to_plain_reply(clean_registry, fake_llm, monkeypatch):
    captured = {}

    def _plain(text, history, persona, user_name="", channel="voice"):
        captured["used"] = True
        return "plain answer"

    monkeypatch.setattr(va, "_generate_reply_sync", _plain, raising=False)
    out = _run(va.generate_reply("hi", [], "p", "", "chat", CTX))
    assert out == "plain answer" and captured["used"]


def test_tool_path_crash_falls_back_to_plain_reply(clean_registry, fake_llm, monkeypatch):
    """Tools are an enhancement, not a dependency."""
    registry.register(_spec())

    async def _explode(*a, **k):
        raise RuntimeError("loop broke")

    monkeypatch.setattr(va, "_generate_reply_with_tools", _explode, raising=False)
    monkeypatch.setattr(
        va, "_generate_reply_sync",
        lambda *a, **k: "fallback answer", raising=False,
    )
    assert _run(va.generate_reply("hi", [], "p", "", "chat", CTX)) == "fallback answer"


def test_tools_disabled_flag_takes_the_plain_path(clean_registry, fake_llm, monkeypatch):
    registry.register(_spec())
    monkeypatch.setattr(va.settings, "VOICE_TOOLS_ENABLED", False, raising=False)
    monkeypatch.setattr(
        va, "_generate_reply_sync",
        lambda *a, **k: "no tools here", raising=False,
    )
    assert _run(va.generate_reply("hi", [], "p", "", "chat", CTX)) == "no tools here"


def test_no_tool_context_is_byte_identical_to_before(clean_registry, monkeypatch):
    """Every existing caller passes no context and must be unaffected."""
    seen = {}
    monkeypatch.setattr(
        va, "_generate_reply_sync",
        lambda *a, **k: seen.update(args=a) or "same as always", raising=False,
    )
    assert _run(va.generate_reply("hi", [], "p")) == "same as always"
    assert seen["args"][0] == "hi"


# ── Date/time injection ───────────────────────────────────────────────────

def test_prompt_carries_the_clock_and_the_absolute_date_rule():
    from datetime import datetime, timezone as _tz
    pinned = datetime(2026, 7, 27, 6, 30, tzinfo=_tz.utc)
    system, _ = va.build_prompt(
        "book me in", [], "persona", "", "chat",
        now=pinned, timezone_name="Asia/Manila",
    )
    assert "Monday, July 27, 2026" in system
    assert "Asia/Manila" in system
    assert "2:30 PM" in system            # UTC+8
    assert "ISO 8601" in system           # tool args must be absolute


def test_unknown_timezone_degrades_to_utc():
    from datetime import datetime, timezone as _tz
    pinned = datetime(2026, 7, 27, 6, 30, tzinfo=_tz.utc)
    system, _ = va.build_prompt(
        "hi", [], "", "", "chat", now=pinned, timezone_name="Not/AZone",
    )
    assert "UTC" in system
    assert "6:30 AM" in system


def test_clock_absent_when_not_requested():
    """Existing callers pass neither, and their prompt must not change."""
    system, _ = va.build_prompt("hi", [], "persona")
    assert "Right now it is" not in system


# ── Response parsing ──────────────────────────────────────────────────────

def test_parse_handles_dict_and_object_shapes():
    from app.services.ollama_processor import OllamaProcessor as OP

    as_dict = OP._parse_chat_response(
        {"message": {"content": "hi", "tool_calls": [
            {"function": {"name": "lookup", "arguments": {"a": 1}}}]}}
    )
    assert as_dict["content"] == "hi"
    assert as_dict["tool_calls"][0]["name"] == "lookup"
    assert as_dict["tool_calls"][0]["arguments"] == {"a": 1}

    class _Fn:
        name, arguments = "lookup", {"a": 2}

    class _Call:
        function = _Fn()

    class _Msg:
        content, tool_calls = "yo", [_Call()]

    class _Resp:
        message = _Msg()

    as_obj = OP._parse_chat_response(_Resp())
    assert as_obj["content"] == "yo"
    assert as_obj["tool_calls"][0]["arguments"] == {"a": 2}


def test_parse_accepts_json_string_arguments():
    from app.services.ollama_processor import OllamaProcessor as OP
    out = OP._parse_chat_response(
        {"message": {"content": "", "tool_calls": [
            {"function": {"name": "lookup", "arguments": '{"when": "2pm"}'}}]}}
    )
    assert out["tool_calls"][0]["arguments"] == {"when": "2pm"}


def test_parse_drops_malformed_calls_instead_of_failing():
    """Answering without the tool beats killing the turn over odd JSON."""
    from app.services.ollama_processor import OllamaProcessor as OP
    out = OP._parse_chat_response(
        {"message": {"content": "text survives", "tool_calls": [
            {"function": {"name": None}},
            {"function": {"name": "ok", "arguments": "not json"}},
            {"function": {"name": "good", "arguments": {"x": 1}}},
        ]}}
    )
    assert out["content"] == "text survives"
    names = [c["name"] for c in out["tool_calls"]]
    assert "good" in names and None not in names


# ── Built-in tool ─────────────────────────────────────────────────────────

def test_builtin_time_tool_registers_and_runs(clean_registry):
    from app.services.voice_tools.builtin import register_builtins
    from app.services.voice_tools.registry import get_spec
    register_builtins()
    assert get_spec("get_current_time") is not None
    out = run_tool("get_current_time", {"timeZone": "Asia/Manila"}, CTX)
    assert "Asia/Manila" in out and "It is currently" in out


def test_builtin_time_tool_survives_a_bad_timezone(clean_registry):
    from app.services.voice_tools.builtin import register_builtins
    register_builtins()
    assert "It is currently" in run_tool("get_current_time", {"timeZone": "Nope/Nope"}, CTX)
