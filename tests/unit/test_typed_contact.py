"""Letting a caller TYPE their email and phone during a spoken call.

Speech-to-text is excellent at conversation and bad at exact strings. A real
booking was made against "Raymark.foliorina@gmail.com" — plausible enough that
Cal.com accepted it, close enough that nobody noticed, and wrong enough that
the confirmation reached no one. A phone number mis-heard by one digit fails
the same way, silently, and nothing in the system can tell.

So when the assistant needs contact details mid-call, it asks for them in
writing. An offer, never a gate.
"""
import asyncio

import pytest

import app.services.voice_tools.providers.calcom as cal
from app.routes import voice_agent as VA
from app.services.voice_tools.base import ToolContext


def _ctx(channel="voice"):
    return ToolContext(user_id="owner-1", timezone="UTC", channel=channel, surface="widget")


# ── when it asks ───────────────────────────────────────────────────────────

def test_a_spoken_call_missing_contact_asks_for_typing():
    ctx = _ctx()
    cal._ask_for_typed_contact(ctx, {"name": "Ada"}, {})
    assert ctx.extra.get("needs_typed_contact")


def test_a_chat_never_gets_a_form():
    """They are already typing — the string is already exact, so a box would be
    an interruption for nothing."""
    ctx = _ctx(channel="chat")
    cal._ask_for_typed_contact(ctx, {"name": "Ada"}, {})
    assert "needs_typed_contact" not in ctx.extra


def test_it_asks_only_for_what_is_missing():
    ctx = _ctx()
    cal._ask_for_typed_contact(ctx, {"name": "Ada", "phone": "555-0100"},
                               {"require_email": True})
    assert ctx.extra["needs_typed_contact"] == ["email"]


def test_nothing_is_asked_when_the_details_are_already_there():
    ctx = _ctx()
    cal._ask_for_typed_contact(ctx, {"name": "Ada", "email": "a@b.com"}, {})
    assert "needs_typed_contact" not in ctx.extra


# ── the controller side ────────────────────────────────────────────────────

class _WS:
    def __init__(self):
        self.sent = []

    async def send_json(self, payload):
        self.sent.append(payload)


def _controller(ws, ctx):
    c = VA.VoiceTurnController.__new__(VA.VoiceTurnController)
    c.websocket = ws
    c.tool_context = ctx
    c.asked_for_typed_contact = False
    c.typing_until = 0.0
    c.state = VA.TurnState.LISTENING
    return c


@pytest.fixture(autouse=True)
def _capture(monkeypatch):
    async def _safe_send(ws, payload):
        await ws.send_json(payload)
    monkeypatch.setattr(VA, "_safe_send", _safe_send)


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_the_client_is_told_which_fields_to_show():
    ctx = _ctx()
    ctx.extra["needs_typed_contact"] = ["email", "phone"]
    c = _controller(_WS(), ctx)
    _run(c._maybe_request_typed_contact())
    msg = c.websocket.sent[0]
    assert msg["type"] == "request_details"
    assert msg["fields"] == ["email", "phone"]


def test_it_asks_once_per_call():
    """A box that reappears every turn is worse than the mis-hearing it is
    trying to prevent."""
    ctx = _ctx()
    c = _controller(_WS(), ctx)
    for _ in range(4):
        ctx.extra["needs_typed_contact"] = ["email"]
        _run(c._maybe_request_typed_contact())
    assert len(c.websocket.sent) == 1


def test_typed_details_re_enter_the_conversation_normally(monkeypatch):
    """Fed in as an ordinary turn, so the model, the tools and the transcript
    all behave exactly as before — the only difference is the characters came
    from a keyboard."""
    ctx = _ctx()
    c = _controller(_WS(), ctx)
    heard = {}

    async def fake_turn(text):
        heard["text"] = text
    c.handle_turn = fake_turn

    _run(c.submit_typed_contact(email="ada@example.com", phone="555-0100"))
    assert "ada@example.com" in heard["text"]
    assert "555-0100" in heard["text"]
    assert any(m.get("type") == "transcript_user" for m in c.websocket.sent), \
        "the caller cannot see what was sent on their behalf"


def test_an_empty_submission_does_nothing():
    ctx = _ctx()
    c = _controller(_WS(), ctx)
    called = {"n": 0}

    async def fake_turn(text):
        called["n"] += 1
    c.handle_turn = fake_turn

    _run(c.submit_typed_contact(email="  ", phone=""))
    assert called["n"] == 0


# ── the widget ─────────────────────────────────────────────────────────────

def test_the_widget_renders_and_sends_the_form():
    from pathlib import Path
    js = Path("frontend/public/widget.js").read_text(encoding="utf-8")
    assert "request_details" in js
    assert "contact_details" in js
    assert "d-email" in js and "d-phone" in js


def test_the_form_can_be_declined():
    """It is an offer. Someone who would rather say it out loud must be able
    to, and the call must carry on unchanged."""
    from pathlib import Path
    js = Path("frontend/public/widget.js").read_text(encoding="utf-8")
    assert "Say it instead" in js


def test_an_obviously_broken_email_is_caught_before_sending():
    """The whole point is exactness. Letting "ada@gmail" through would book
    against an address that can never receive anything — the original bug with
    extra steps."""
    from pathlib import Path
    js = Path("frontend/public/widget.js").read_text(encoding="utf-8")
    assert "does not look complete" in js


def test_hanging_up_clears_the_form():
    from pathlib import Path
    js = Path("frontend/public/widget.js").read_text(encoding="utf-8")
    stop = js[js.index("function stopVoice"):]
    assert "hideDetailsForm" in stop[:400]


# ── the two ways a form quietly fails ──────────────────────────────────────

def test_a_submission_during_the_reply_is_queued_not_dropped():
    """The form appears the moment the assistant starts speaking, and a turn
    arriving then is normally discarded so the agent cannot answer its own
    voice. A button press is not the microphone. Dropping it would leave the
    visitor looking at a form that did nothing."""
    ctx = _ctx()
    c = _controller(_WS(), ctx)
    c.state = VA.TurnState.REPLYING
    c.reply_lock = asyncio.Lock()
    got = {}

    async def fake_turn(text):
        got["text"] = text
    c.handle_turn = fake_turn

    async def scenario():
        task = asyncio.ensure_future(
            c.submit_typed_contact(email="ada@example.com"))
        await asyncio.sleep(0.4)              # still mid-reply
        assert "text" not in got, "delivered while the agent was still talking"
        c.state = VA.TurnState.LISTENING      # the reply finishes
        await asyncio.wait_for(task, timeout=3)

    asyncio.new_event_loop().run_until_complete(scenario())
    assert "ada@example.com" in got["text"]


def test_a_reply_that_never_ends_does_not_hang_the_socket():
    """Bounded wait. A turn that never finishes is a broken call, and blocking
    on it forever would wedge the socket too."""
    ctx = _ctx()
    c = _controller(_WS(), ctx)
    c.state = VA.TurnState.REPLYING
    called = {"n": 0}

    async def fake_turn(text):
        called["n"] += 1
    c.handle_turn = fake_turn
    c._wait_until_listening = lambda limit=0.3: VA.VoiceTurnController._wait_until_listening(c, 0.3)

    _run(asyncio.wait_for(c.submit_typed_contact(email="ada@example.com"), timeout=5))
    assert called["n"] == 0, "handed a turn to an agent that was still talking"


def test_someone_typing_is_not_asked_if_they_are_still_there():
    """The wind-down fires after fifteen seconds of silence. Filling in a form
    is fifteen seconds of silence — it would interrupt them while they answer
    the question they were just asked."""
    ctx = _ctx()
    ctx.extra["needs_typed_contact"] = ["email"]
    c = _controller(_WS(), ctx)
    _run(c._maybe_request_typed_contact())
    assert c.typing_until > __import__("time").time() + 30


def test_the_grace_ends_so_an_ignored_form_cannot_hold_a_call_open():
    assert VA.TYPING_GRACE_SEC <= 120


def test_sending_the_form_clears_the_grace():
    ctx = _ctx()
    c = _controller(_WS(), ctx)
    c.typing_until = __import__("time").time() + 999

    async def fake_turn(text):
        pass
    c.handle_turn = fake_turn

    _run(c.submit_typed_contact(email="ada@example.com"))
    assert c.typing_until == 0.0
