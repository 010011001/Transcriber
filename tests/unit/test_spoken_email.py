"""Rebuilding an email address a caller read out loud.

Nobody says "@". It arrives as "at" — or, observed live on a real booking call,
not at all:

    CALLER : "My number is 1 2 3 4 5 6 7 8 and my email is Raymark gmail.com."

which would have been stored as an address that can never receive anything.
"""
import pytest

from app.services import voice_agent_service as va


@pytest.mark.parametrize("spoken,expected", [
    ("my email is Raymark gmail.com", "Raymark@gmail.com"),
    ("my email is raymark at gmail dot com", "raymark@gmail.com"),
    ("my email is raymark at gmail.com", "raymark@gmail.com"),
    ("reymark.fallorina at gmail dot com", "REDACTED_PRIVATE_CREDENTIAL"),
    ("john.smith at outlook dot co dot uk", "john.smith@outlook.co.uk"),
])
def test_a_dictated_address_is_rebuilt(spoken, expected):
    assert expected in va.normalize_spoken_email(spoken)


@pytest.mark.parametrize("sentence", [
    "visit us at soundinked.com",
    "you can reach us at soundinked.com",
    "contact us at brightsmile.com",
    "see our website soundinked.com for details",
    "I would like to book at 2pm",
    "can I come at 3 tomorrow",
    "the fee is 60 at most",
])
def test_ordinary_english_is_left_alone(sentence):
    """A false positive turns a sentence into gibberish the caller then has to
    correct, which is worse than the problem being solved."""
    assert va.normalize_spoken_email(sentence) == sentence


def test_an_address_that_is_already_correct_is_untouched():
    text = "my email is already raymark@gmail.com"
    assert va.normalize_spoken_email(text) == text


def test_it_never_builds_a_second_at():
    """"its john.smith at outlook dot co dot uk" once produced
    "its@john.smith@outlook.co dot uk"."""
    out = va.normalize_spoken_email("its john.smith at outlook dot co dot uk")
    assert out.count("@") == 1


@pytest.mark.parametrize("text", ["", None, "   "])
def test_nothing_in_nothing_out(text):
    assert va.normalize_spoken_email(text) == text


def test_the_voice_turn_applies_it():
    from pathlib import Path
    src = Path("app/routes/voice_agent.py").read_text(encoding="utf-8")
    assert "normalize_spoken_email(user_text)" in src


def test_it_runs_after_the_digits_pass():
    """Digits first: a phone number read out as words must not be mistaken for
    the local part of an address."""
    from pathlib import Path
    src = Path("app/routes/voice_agent.py").read_text(encoding="utf-8")
    assert src.index("collapse_spoken_digits(user_text)") < \
        src.index("normalize_spoken_email(user_text)")
