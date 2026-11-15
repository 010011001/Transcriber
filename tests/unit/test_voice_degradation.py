"""When speech synthesis breaks, the CALL must not.

Before this, a TTS failure delivered the reply text and said nothing: the
visitor simply stopped hearing anything, with no idea whether the mic still
worked or whether to start over. Every later turn also paid a full
VOICE_TTS_TIMEOUT_SEC with the mic locked for all of it, so a broken provider
made the call feel dead rather than merely quiet.

The conversation is deliberately kept OPEN. Replies still arrive as text and
speech-to-text is untouched, so the visitor can keep talking — only the reply
channel degrades. Closing the socket would throw away a working conversation
and lose its history.
"""
import asyncio

import pytest

from app.routes import voice_agent as VA


class _WS:
    def __init__(self):
        self.sent = []

    async def send_json(self, payload):
        self.sent.append(payload)

    async def send_text(self, text):
        self.sent.append(text)


def _controller(ws=None):
    c = VA.VoiceTurnController.__new__(VA.VoiceTurnController)
    c.websocket = ws or _WS()
    c.tts_failures = 0
    c.text_only = False
    return c


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _types(ws):
    return [m.get("type") for m in ws.sent if isinstance(m, dict)]


@pytest.fixture(autouse=True)
def _capture_send(monkeypatch):
    async def _safe_send(ws, payload):
        await ws.send_json(payload)
    monkeypatch.setattr(VA, "_safe_send", _safe_send)


# ── the visitor is told, once ──────────────────────────────────────────────

def test_the_first_failure_explains_itself(monkeypatch):
    """Silence with no explanation reads as 'this is broken'."""
    c = _controller()
    _run(c._degrade_voice("timeout"))
    assert _types(c.websocket) == ["voice_degraded"]
    msg = c.websocket.sent[0]["message"].lower()
    assert "text" in msg
    assert "hear you" in msg or "speak" in msg, \
        "must say the mic still works — otherwise they start over for nothing"


def test_it_does_not_repeat_every_turn(monkeypatch):
    """A notice on every reply would be its own kind of noise."""
    monkeypatch.setattr(VA.settings, "VOICE_TTS_FAILURES_BEFORE_TEXT", 2)
    c = _controller()
    for _ in range(6):
        _run(c._degrade_voice("error"))
    # once on the first failure, once when it gives up on speech
    assert _types(c.websocket).count("voice_degraded") == 2


# ── giving up on speech ────────────────────────────────────────────────────

def test_one_blip_does_not_kill_voice_for_the_call(monkeypatch):
    monkeypatch.setattr(VA.settings, "VOICE_TTS_FAILURES_BEFORE_TEXT", 2)
    c = _controller()
    _run(c._degrade_voice("timeout"))
    assert c.text_only is False, "a single bad turn should still retry next time"


def test_it_gives_up_at_the_threshold(monkeypatch):
    monkeypatch.setattr(VA.settings, "VOICE_TTS_FAILURES_BEFORE_TEXT", 2)
    c = _controller()
    _run(c._degrade_voice("timeout"))
    _run(c._degrade_voice("timeout"))
    assert c.text_only is True
    assert c.websocket.sent[-1]["text_only"] is True


def test_the_threshold_is_more_than_one():
    """Dropping voice for a whole call on one bad turn is too eager."""
    from app.config import settings
    assert settings.VOICE_TTS_FAILURES_BEFORE_TEXT >= 2


def test_a_good_turn_clears_the_streak():
    """Two failures an hour apart are not a broken provider."""
    import re
    from pathlib import Path
    src = Path("app/routes/voice_agent.py").read_text(encoding="utf-8")
    body = src[src.index("async def _reply"):src.index("async def _degrade_voice")]
    assert re.search(r"self\.tts_failures\s*=\s*0", body), \
        "a successful synthesis never resets the counter"


def test_text_only_stops_paying_the_tts_timeout():
    """Every further attempt costs a full timeout with the mic locked — which is
    what made a broken-TTS call feel dead rather than quiet."""
    from pathlib import Path
    src = Path("app/routes/voice_agent.py").read_text(encoding="utf-8")
    body = src[src.index("async def _reply"):src.index("async def _degrade_voice")]
    guard = body.index("if self.text_only:")
    assert guard < body.index("synthesize"), "TTS is still attempted after giving up on it"


# ── what must NOT happen ───────────────────────────────────────────────────

def test_the_session_is_never_closed_by_degradation():
    """The conversation still works — closing it would throw away a working
    chat and its history."""
    c = _controller()
    _run(c._degrade_voice("timeout"))
    _run(c._degrade_voice("timeout"))
    for m in c.websocket.sent:
        assert m.get("type") not in ("voice_unavailable", "session_ending"), \
            "degradation must not tear the session down"


def test_degradation_is_recorded_as_a_swallowed_error():
    from pathlib import Path
    src = Path("app/routes/voice_agent.py").read_text(encoding="utf-8")
    assert "voice.tts.degraded" in src


# ── the clients act on it ──────────────────────────────────────────────────

def test_the_widget_handles_voice_degraded():
    from pathlib import Path
    js = _archived_voice_widget()
    assert "voice_degraded" in js
    assert "voiceDegraded" in js
    # It must NOT be routed through stopVoice — the mic keeps working.
    block = js[js.index("data.type === 'voice_degraded'"):]
    block = block[:block.index("else if")]
    assert "stopVoice" not in block, "the widget kills the mic on a recoverable degradation"


def test_the_widget_stops_claiming_it_is_speaking():
    """'Speaking…' with no audio coming leaves someone waiting for a sound that
    never arrives."""
    from pathlib import Path
    js = _archived_voice_widget()
    assert "state.voiceDegraded ? 'Typing a reply…'" in js


def test_a_new_session_starts_optimistic():
    """TTS may be fixed by the time they tap the mic again."""
    from pathlib import Path
    js = _archived_voice_widget()
    stop = js[js.index("function stopVoice"):]
    stop = stop[:stop.index("\n  }")]
    assert "voiceDegraded = false" in stop


def test_the_in_app_page_releases_its_mic_gate():
    """That gate keys off playback. With no audio coming it would never open,
    leaving the mic shut for the rest of the call."""
    from pathlib import Path
    ts = Path("frontend/src/hooks/useVoiceAgent.ts").read_text(encoding="utf-8")
    block = ts[ts.index("case 'voice_degraded'"):]
    block = block[:block.index("break;")]
    assert "speakingRef.current = false" in block


def _archived_voice_widget():
    # The production widget is text-only; preserve rollback-client regression coverage.
    import tarfile
    with tarfile.open('archive/assistant-voice-2026-11-15/source.tar.gz') as archive:
        return archive.extractfile('frontend/public/widget.js').read().decode('utf-8')
