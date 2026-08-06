"""How a visitor is allowed to talk to the widget: chat, voice, or both.

`mode` is authoritative. `voice_enabled` predates it and is kept in step by the
update path only, so anything still reading it stays correct — nothing new
should. The pair can only be written together, in one place, which is what
stops them drifting.
"""
import pytest

from app.services import widget_service as ws


# ── reading the mode ───────────────────────────────────────────────────────

@pytest.mark.parametrize("mode", ["chat", "voice", "both"])
def test_the_stored_mode_is_used(mode):
    assert ws.widget_mode({"mode": mode}) == mode


def test_it_is_case_and_whitespace_tolerant():
    assert ws.widget_mode({"mode": " Voice "}) == "voice"


@pytest.mark.parametrize("row,expected", [
    ({"voice_enabled": True}, "both"),
    ({"voice_enabled": False}, "chat"),
    ({}, "chat"),
])
def test_a_row_written_before_the_column_existed(row, expected):
    """An un-migrated database must behave exactly as its owner configured,
    not silently switch everyone to voice."""
    assert ws.widget_mode(row) == expected


def test_an_unknown_value_falls_back_rather_than_crashing():
    assert ws.widget_mode({"mode": "telepathy", "voice_enabled": True}) == "both"
    assert ws.widget_mode({"mode": "", "voice_enabled": False}) == "chat"


# ── voice availability follows the mode ────────────────────────────────────

def test_chat_only_reports_voice_off(monkeypatch):
    out = ws.voice_capacity({"id": "w1", "mode": "chat", "voice_enabled": True})
    assert out == {"available": False, "reason": "off"}


def test_voice_only_does_not_report_itself_off(monkeypatch):
    monkeypatch.setattr(ws, "get_voice_daily_count", lambda _id: 0)
    from app.services import voice_agent_service as va
    monkeypatch.setattr(va, "get_active_voice_count", lambda: 0)
    out = ws.voice_capacity({"id": "w1", "mode": "voice", "voice_daily_cap": 20})
    assert out["available"] is True


def test_the_daily_cap_still_applies(monkeypatch):
    """Mode says what is offered; the cap still says what is affordable."""
    monkeypatch.setattr(ws, "get_voice_daily_count", lambda _id: 20)
    out = ws.voice_capacity({"id": "w1", "mode": "both", "voice_daily_cap": 20})
    assert out == {"available": False, "reason": "daily_cap"}


# ── writing it ─────────────────────────────────────────────────────────────

class _Q:
    def __init__(self, sink): self.sink = sink
    def update(self, row): self.sink["row"] = row; return self
    def select(self, *a): return self
    def eq(self, *a): return self
    def limit(self, *a): return self
    def execute(self): return type("R", (), {"data": [{"id": "w1", **self.sink.get("row", {})}]})()


@pytest.fixture
def sink(monkeypatch):
    box = {}
    monkeypatch.setattr(
        "app.services.supabase_client.get_supabase_client",
        lambda: type("C", (), {"from_": lambda s, t: _Q(box)})())
    return box


@pytest.mark.parametrize("mode,expected_voice", [
    ("chat", False), ("voice", True), ("both", True),
])
def test_voice_enabled_is_kept_in_step(sink, mode, expected_voice):
    """Two fields describing one thing drift unless one place writes both."""
    ws.update_widget("owner-1", "w1", {"mode": mode})
    assert sink["row"]["mode"] == mode
    assert sink["row"]["voice_enabled"] is expected_voice


def test_an_unknown_mode_is_refused(sink):
    with pytest.raises(ws.WidgetError) as e:
        ws.update_widget("owner-1", "w1", {"mode": "telepathy"})
    assert e.value.code == "bad_mode"


def test_other_fields_still_update(sink):
    ws.update_widget("owner-1", "w1", {"daily_conversation_cap": 50})
    assert sink["row"]["daily_conversation_cap"] == 50
    assert "voice_enabled" not in sink["row"], "an untouched field was rewritten"
