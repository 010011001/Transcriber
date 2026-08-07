"""Asking the database the same question once per turn, not once per tool.

Visible in the logs of a live call: five identical user_connections queries in
a row, one per booking tool, every single turn. All five ask the same thing —
"does this account have a calendar connected" — and every one of them is
latency the caller waits through before the model starts thinking.
"""
from app.services.voice_tools import registry
from app.services.voice_tools.base import ToolContext, ToolSpec


CTX = ToolContext(user_id="owner-1", channel="voice", surface="widget")


def _spec(name, booking=False, connection=None):
    s = ToolSpec(name=name, description="d", parameters={}, handler=lambda a, c: "")
    if booking:
        s._requires_booking = True
    if connection:
        s._requires_connection = connection
    return s


def test_five_booking_tools_ask_once(monkeypatch):
    calls = {"n": 0}

    def counted(user_id):
        calls["n"] += 1
        return True

    import app.services.voice_tools.providers.booking as booking
    monkeypatch.setattr(booking, "booking_available", counted)
    monkeypatch.setattr(registry, "_REGISTRY", {
        n: _spec(n, booking=True) for n in
        ("check_availability", "book_appointment", "find_booking",
         "reschedule_appointment", "cancel_appointment")
    })

    specs = registry.get_tool_specs(CTX)
    assert len(specs) == 5
    assert calls["n"] == 1, f"asked the database {calls['n']} times for one answer"


def test_a_negative_answer_is_cached_too(monkeypatch):
    """The miss path is the one that runs for every account WITHOUT a calendar,
    which is most of them."""
    calls = {"n": 0}

    def counted(user_id):
        calls["n"] += 1
        return False

    import app.services.voice_tools.providers.booking as booking
    monkeypatch.setattr(booking, "booking_available", counted)
    monkeypatch.setattr(registry, "_REGISTRY", {
        n: _spec(n, booking=True) for n in ("a", "b", "c")
    })

    assert registry.get_tool_specs(CTX) == []
    assert calls["n"] == 1


def test_different_connection_kinds_are_cached_separately(monkeypatch):
    seen = []

    def counted(user_id, provider):
        seen.append(provider)
        return provider == "calcom"

    import app.services.connection_service as cs
    monkeypatch.setattr(cs, "has_connection", counted)
    monkeypatch.setattr(registry, "_REGISTRY", {
        "a": _spec("a", connection="calcom"),
        "b": _spec("b", connection="calcom"),
        "c": _spec("c", connection="webhook"),
    })

    names = sorted(s.name for s in registry.get_tool_specs(CTX))
    assert names == ["a", "b"]
    assert sorted(seen) == ["calcom", "webhook"], f"asked more than once each: {seen}"


def test_the_cache_does_not_outlive_the_turn(monkeypatch):
    """An owner who connects a calendar must see it on their NEXT message, not
    after some cache expires."""
    calls = {"n": 0}

    def counted(user_id):
        calls["n"] += 1
        return True

    import app.services.voice_tools.providers.booking as booking
    monkeypatch.setattr(booking, "booking_available", counted)
    monkeypatch.setattr(registry, "_REGISTRY", {"a": _spec("a", booking=True)})

    registry.get_tool_specs(CTX)
    registry.get_tool_specs(CTX)
    assert calls["n"] == 2, "availability was cached across turns"


def test_a_failing_lookup_still_hides_the_tool(monkeypatch):
    import app.services.voice_tools.providers.booking as booking

    def boom(user_id):
        raise RuntimeError("database down")

    monkeypatch.setattr(booking, "booking_available", boom)
    monkeypatch.setattr(registry, "_REGISTRY", {"a": _spec("a", booking=True)})
    assert registry.get_tool_specs(CTX) == []
