"""A voice turn must never end in silence, and dictated digits must be digits.

Both reported from one widget conversation on 2026-08-05 (dental clinic):

  1. the caller read out a phone number and the transcript showed "one, two,
     three, four, five, six, seven, eight, nine" — words, not a number. Useless
     on screen and useless as the `phone` argument to a booking tool.
  2. the assistant then stopped answering entirely. Two consecutive user turns
     got NO reply, no audio and no error, while the widget still said
     "Listening… speak now". The caller talked to a dead session until the idle
     watchdog hung up 30s later.

(2) was `if not reply: return` in _reply. generate_reply yields "" whenever the
model produces empty content — no exception, nothing logged — so the turn ended
in total silence and the session looked alive.
"""
import re
from pathlib import Path

import pytest

from app.services import voice_agent_service as VA


# ── dictated digits ────────────────────────────────────────────────────────

@pytest.mark.parametrize("spoken,expected", [
    ("Sure that's going to be one, two, three, four, five, six, seven, eight, nine.",
     "Sure that's going to be 123456789."),
    ("my number is oh nine one seven one two three four five six seven",
     "my number is 09171234567"),
    ("it's five five five one two three four",
     "it's 5551234"),
])
def test_a_dictated_number_becomes_digits(spoken, expected):
    assert VA.collapse_spoken_digits(spoken) == expected


@pytest.mark.parametrize("text", [
    "I would like to book one appointment",
    "one moment please",
    "between four and five please",
    "call me on one two three",          # only 3 — too short to trust
    "Can you tell me the office hours?",
    "I am available on Friday around 4 p.m.",
])
def test_ordinary_prose_is_left_completely_alone(text):
    """Collapsing every stray number word would turn 'one appointment' into
    '1 appointment' and 'between four and five' into nonsense."""
    assert VA.collapse_spoken_digits(text) == text


def test_punctuation_around_the_run_survives():
    assert VA.collapse_spoken_digits("ok, one two three four, thanks") == "ok, 1234, thanks"


def test_two_separate_runs_both_collapse():
    out = VA.collapse_spoken_digits("home one two three four work five six seven eight")
    assert "1234" in out and "5678" in out


def test_empty_and_none_safe():
    assert VA.collapse_spoken_digits("") == ""
    assert VA.collapse_spoken_digits(None) is None


def test_the_run_threshold_is_deliberate():
    assert VA._MIN_SPOKEN_DIGIT_RUN >= 4, \
        "a shorter run is far more likely to be prose than a dictated number"


# ── the silent turn ────────────────────────────────────────────────────────

def test_reply_never_returns_silently_on_an_empty_model_response():
    """The exact bug: `if not reply: return` gave the caller nothing at all."""
    src = Path("app/routes/voice_agent.py").read_text(encoding="utf-8")
    body = src[src.index("async def _reply"):src.index("IDLE_NUDGES")]

    start = body.index("if not reply:")
    end = body.index("EMPTY_REPLY_RECOVERY", start)
    branch = body[start:end]
    code = [ln.split("#", 1)[0] for ln in branch.splitlines()]
    assert not any(ln.strip() == "return" for ln in code), \
        "a turn can still end in silence — the caller gets no text and no audio"


def test_the_recovery_line_asks_for_something():
    """An apology leaves the caller unsure whose turn it is. A question does not."""
    from app.routes.voice_agent import EMPTY_REPLY_RECOVERY
    assert EMPTY_REPLY_RECOVERY.strip().endswith("?")


def test_an_empty_reply_is_recorded_as_a_swallowed_error():
    """It used to leave no trace anywhere, which is why the live case could only
    be diagnosed from the saved transcript."""
    src = Path("app/routes/voice_agent.py").read_text(encoding="utf-8")
    assert "voice.reply.empty" in src
    assert "swallow(" in src


def test_dictated_digits_are_collapsed_before_the_turn_is_recorded():
    """Once, at the top of handle_turn — so the transcript, the history and the
    model all see the same thing."""
    src = Path("app/routes/voice_agent.py").read_text(encoding="utf-8")
    body = src[src.index("async def handle_turn"):src.index("async def speak_aside")]
    assert "collapse_spoken_digits" in body
    assert body.index("collapse_spoken_digits") < body.index("self.turns.append"), \
        "collapsed after the turn was recorded — the transcript would still show words"
