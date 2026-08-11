

# ── Trigger accuracy, from a 2026-08-11 probe ──────────────────────────────────

import pytest
from app.services import coach_service as _cs


@pytest.mark.parametrize("text", [
    "That's more expensive than we expected.",
    "Honestly that's a bit more than we budgeted.",
    "This is over budget for us.",
    "It's quite pricey compared to what we pay now.",
    "That seems steep.",
])
def test_sales_coach_fires_on_price_objections(text):
    """A price objection is the moment a salesperson most needs a line, and the
    coach was silent for the most natural phrasings of one. Only the literal
    'too expensive' was listed, so 'more expensive than we expected' — a
    textbook objection — produced nothing."""
    assert _cs._triggers(text, "sales"), f"sales coach stayed silent on: {text}"


@pytest.mark.parametrize("mode", ["interview", "sales", "discovery"])
@pytest.mark.parametrize("text", [
    "Can you hear me okay?",
    "Sorry, can you repeat that?",
    "You're on mute.",
    "Let me share my screen.",
    "Can you see my screen?",
])
def test_coach_stays_quiet_during_call_logistics(mode, text):
    """Every mode regex ends with `\\?$`, so mic checks summoned a coaching
    suggestion. Interrupting two people who are still sorting out their audio is
    how the feature gets switched off."""
    assert not _cs._triggers(text, mode), f"{mode} coach fired on logistics: {text}"


def test_logistics_filter_does_not_swallow_a_real_question():
    """The suppression is length-guarded on purpose — a mic check followed by a
    genuine question must still coach."""
    assert _cs._triggers(
        "Can you hear me? Good. So tell me about a time you led a team.",
        "interview",
    )
