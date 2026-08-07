"""Waiting for the caller to finish, and not looping when we mishear them.

Both reported from the same live widget call: "a slight pause already sent it"
and a reply loop of "Sorry, I didn't catch that". They are one problem seen
twice — a turn committed at 400ms hands the model half a sentence, and half a
sentence is exactly what it returns nothing for.
"""
from urllib.parse import parse_qs, urlparse

import pytest

from app.config import settings
from app.services import assemblyai_service as aai
from app.routes import voice_agent as VA


def _params(url):
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


# ── a conversation is not a transcript ─────────────────────────────────────

def test_a_conversation_waits_longer_than_a_transcript():
    """Transcribing a playing video wants turns to commit DURING speech;
    talking to someone wants the opposite. Sharing one number cannot serve
    both."""
    talk = _params(aai._build_rt_url(conversational=True))
    scribe = _params(aai._build_rt_url())
    assert int(talk["min_end_of_turn_silence_when_confident"]) > \
        int(scribe["min_end_of_turn_silence_when_confident"])


def test_it_waits_long_enough_for_a_think_pause():
    """400ms cut people off mid-sentence. A natural mid-sentence pause is
    comfortably under a second."""
    talk = _params(aai._build_rt_url(conversational=True))
    assert int(talk["min_end_of_turn_silence_when_confident"]) >= 900


def test_it_does_not_wait_so_long_the_reply_feels_broken():
    talk = _params(aai._build_rt_url(conversational=True))
    assert int(talk["min_end_of_turn_silence_when_confident"]) <= 1500


def test_it_needs_stronger_evidence_before_closing_a_turn():
    """At 0.4 a turn ends on weak evidence, which is what made a short pause
    enough on its own."""
    talk = _params(aai._build_rt_url(conversational=True))
    scribe = _params(aai._build_rt_url())
    assert float(talk["end_of_turn_confidence_threshold"]) > \
        float(scribe["end_of_turn_confidence_threshold"])


def test_a_turn_still_closes_eventually():
    """However unsure it is, the agent must not wait forever on someone who
    has simply stopped talking."""
    talk = _params(aai._build_rt_url(conversational=True))
    assert 0 < int(talk["max_turn_silence"]) <= 4000


def test_transcription_endpointing_is_untouched():
    """Live Transcript was tuned deliberately; this must not move it."""
    scribe = _params(aai._build_rt_url())
    assert int(scribe["min_end_of_turn_silence_when_confident"]) == \
        settings.ASSEMBLYAI_MIN_EOT_SILENCE
    assert float(scribe["end_of_turn_confidence_threshold"]) == \
        settings.ASSEMBLYAI_EOT_CONFIDENCE


def test_the_model_choice_still_works_alongside_it():
    url = aai._build_rt_url("universal-streaming-multilingual", conversational=True)
    p = _params(url)
    assert p["speech_model"] == "universal-streaming-multilingual"
    assert int(p["min_end_of_turn_silence_when_confident"]) == settings.VOICE_EOT_SILENCE_MS


@pytest.mark.parametrize("route", ["app/routes/voice_agent.py",
                                   "app/routes/widget_voice.py"])
def test_both_voice_surfaces_ask_for_it(route):
    from pathlib import Path
    assert "conversational=True" in Path(route).read_text(encoding="utf-8")


@pytest.mark.parametrize("route", ["app/routes/live.py",
                                   "app/routes/tts_translator_ws.py"])
def test_transcription_surfaces_do_not(route):
    from pathlib import Path
    assert "conversational=True" not in Path(route).read_text(encoding="utf-8")


# ── mishearing twice must not sound like a stuck record ────────────────────

def test_the_second_empty_reply_says_something_different():
    """Repeating the same apology is what made one missed turn read as a loop."""
    assert VA.EMPTY_REPLY_ESCALATION != VA.EMPTY_REPLY_RECOVERY


def test_the_escalation_offers_a_way_out():
    """By the second failure, "say it again" has already not worked."""
    text = VA.EMPTY_REPLY_ESCALATION.lower()
    assert "type" in text
    assert "say it again" not in text


def test_a_good_turn_clears_the_streak():
    """Two mishearings ten minutes apart are not a loop."""
    import re
    from pathlib import Path
    src = Path("app/routes/voice_agent.py").read_text(encoding="utf-8")
    body = src[src.index("async def _reply"):src.index("async def _degrade_voice")]
    assert re.search(r"self\.empty_replies\s*=\s*0", body), \
        "a real reply never resets the counter"
