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
    # handle_turn is what puts a user turn on screen. Sending one from here as
    # well had the visitor watching their own address appear twice — seen in
    # the live call this was built for.
    assert not [m for m in c.websocket.sent if m.get("type") == "transcript_user"], \
        "the typed line is echoed twice"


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
    js = _archived_voice_widget()
    assert "request_details" in js
    assert "contact_details" in js
    assert "d-email" in js and "d-phone" in js


def test_the_form_can_be_declined():
    """It is an offer. Someone who would rather say it out loud must be able
    to, and the call must carry on unchanged."""
    from pathlib import Path
    js = _archived_voice_widget()
    assert "Say it instead" in js


def test_an_obviously_broken_email_is_caught_before_sending():
    """The whole point is exactness. Letting "ada@gmail" through would book
    against an address that can never receive anything — the original bug with
    extra steps."""
    from pathlib import Path
    js = _archived_voice_widget()
    assert "does not look complete" in js


def test_hanging_up_clears_the_form():
    from pathlib import Path
    js = _archived_voice_widget()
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


# ── the trigger that would have caught the original incident ───────────────
#
# The booking that arrived at "Raymark.foliorina@gmail.com" had an email on it
# the whole time. Nothing was missing, so a form triggered by MISSING details
# would never have appeared. The form has to be on screen while the address is
# being dictated.

import app.services.voice_agent_service as VAS
import pytest as _pytest


@_pytest.mark.parametrize("reply, expected", [
    ("What's your email address?", ["email"]),
    ("Could you give me your phone number?", ["phone"]),
    ("May I have your email and a contact number?", ["email", "phone"]),
    ("Can you spell your email for me?", ["email"]),
    ("And what's the best number to reach you on?", ["phone"]),
    # A read-back is the best moment of all: they can correct a mis-heard
    # address instead of confirming one they never said.
    ("Your email is ada at example dot com, is that right?", ["email"]),
])
def test_a_reply_asking_for_details_opens_the_form(reply, expected):
    assert VAS.asks_for_contact(reply) == expected


@_pytest.mark.parametrize("reply", [
    "A confirmation has been sent to your email.",
    "Check your inbox for the confirmation.",
    "I'll email you a reminder the day before.",
    "Is there anything else I can help with?",
    "Great, you're booked for Friday at 3pm.",
    "We're at 12 High Street, and there's parking behind the building.",
    # "number" alone must not do it: these are numbers nobody should be
    # handed a phone box for.
    "Your booking number is 4831 — can you confirm it?",
    "What is your house number?",
])
def test_talking_about_email_is_not_asking_for_one(reply):
    """A form that pops up while the assistant is telling you it already has
    your address is noise, and noise is what gets a useful prompt ignored."""
    assert VAS.asks_for_contact(reply) == []


def test_one_sentence_does_not_speak_for_the_others():
    assert VAS.asks_for_contact(
        "I've emailed you the details. What is your phone number?") == ["phone"]


def test_the_reply_trigger_reaches_the_client():
    ctx = _ctx()
    c = _controller(_WS(), ctx)
    _run(c._maybe_request_typed_contact("And what's your email address?"))
    assert c.websocket.sent and c.websocket.sent[0]["fields"] == ["email"]


def test_the_tool_note_still_wins_and_is_always_cleared():
    """Left behind, it would fire a turn later against an unrelated reply."""
    ctx = _ctx()
    ctx.extra["needs_typed_contact"] = ["email", "phone"]
    c = _controller(_WS(), ctx)
    _run(c._maybe_request_typed_contact("Thanks, one moment."))
    assert c.websocket.sent[0]["fields"] == ["email", "phone"]
    assert "needs_typed_contact" not in ctx.extra


def test_an_ordinary_reply_shows_nothing():
    ctx = _ctx()
    c = _controller(_WS(), ctx)
    _run(c._maybe_request_typed_contact("We're open until five on Saturdays."))
    assert c.websocket.sent == []


def _archived_voice_widget():
    # The production widget is text-only; preserve rollback-client regression coverage.
    import tarfile
    with tarfile.open('archive/assistant-voice-2026-11-15/source.tar.gz') as archive:
        return archive.extractfile('frontend/public/widget.js').read().decode('utf-8')
