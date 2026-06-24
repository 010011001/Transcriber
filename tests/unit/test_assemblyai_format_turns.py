"""Receive-loop behavior for AssemblyAI v3 with format_turns=true.

Verifies the fix that makes live transcripts punctuated + sentence-split:
  - the FORMATTED turn is what gets committed as final (punctuation preserved),
  - the raw (unformatted) end-of-turn duplicate does NOT double-emit a final,
  - the raw end-of-turn is surfaced as an interim/partial so the UI isn't blank.
"""
import asyncio
import json

import pytest

from app.services.assemblyai_service import AssemblyAIRealtimeSession


class FakeWS:
    """Async-iterable stand-in for the AssemblyAI websocket.

    Yields each queued message once, then stops (ends the receive loop).
    """

    def __init__(self, messages):
        self._messages = [json.dumps(m) for m in messages]

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for m in self._messages:
            yield m


def _run_loop(messages):
    finals = []
    partials = []
    sess = AssemblyAIRealtimeSession(
        on_partial=lambda t: partials.append(t),
        on_final=lambda t, s, e=0.0: finals.append((t, s, e)),
        on_error=lambda m: None,
    )
    sess._ws = FakeWS(messages)
    sess._running = True
    asyncio.run(sess._receive_loop())
    return finals, partials


def test_format_turns_flag_is_on():
    # The wire param is enabled, so the session mirrors it.
    sess = AssemblyAIRealtimeSession(
        on_partial=lambda t: None,
        on_final=lambda *a, **k: None,
        on_error=lambda m: None,
    )
    assert sess._format_turns is True


def test_formatted_turn_committed_raw_not_double_emitted():
    # v3 fires end_of_turn twice: raw first, then formatted.
    raw = {
        "type": "Turn",
        "transcript": "hello there how are you",
        "end_of_turn": True,
        "turn_is_formatted": False,
        "words": [
            {"text": "hello", "start": 0, "end": 500, "word_is_final": True},
            {"text": "there", "start": 500, "end": 900, "word_is_final": True},
        ],
    }
    formatted = {
        "type": "Turn",
        "transcript": "Hello there. How are you?",
        "end_of_turn": True,
        "turn_is_formatted": True,
        "words": [
            {"text": "Hello", "start": 0, "end": 500, "word_is_final": True},
            {"text": "you", "start": 500, "end": 900, "word_is_final": True},
        ],
    }
    finals, partials = _run_loop([raw, formatted])

    # Exactly ONE final, and it is the punctuated/formatted text.
    assert len(finals) == 1
    assert finals[0][0] == "Hello there. How are you?"
    # The raw end-of-turn was surfaced as a partial so the UI isn't blank.
    assert "hello there how are you" in partials


def test_interim_partials_still_flow():
    interim = {
        "type": "Turn",
        "transcript": "hello th",
        "end_of_turn": False,
        "turn_is_formatted": False,
        "words": [],
    }
    formatted = {
        "type": "Turn",
        "transcript": "Hello there.",
        "end_of_turn": True,
        "turn_is_formatted": True,
        "words": [{"text": "Hello", "start": 0, "end": 400, "word_is_final": True}],
    }
    finals, partials = _run_loop([interim, formatted])
    assert "hello th" in partials
    assert len(finals) == 1
    assert finals[0][0] == "Hello there."
