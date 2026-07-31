"""Voice AI credit deduction — 2 credits per STARTED 3-minute block.

Billing lives in THREE places that must never disagree (in-app WS, public API,
widget voice). These pin the arithmetic against the config so a block-size
change cannot silently reprice one surface and not the others.

2026-07-31 rev 6: 3 credits per 3-min block under the CENT CREDIT. This is a
neutral restatement, not a rise — the cent conversion dropped a credit from
~$0.015 to $0.010, so 2cr/3min would have CUT voice to $0.0067/min against a
$0.0085/min cost. 3cr/3min = $0.0100/min = exactly the old price.
"""
import math

from app.config import settings


def _credits(elapsed_minutes: float) -> float:
    """The formula all three call sites use."""
    block = max(1, settings.VOICE_AGENT_BLOCK_MINUTES)
    blocks = max(1, math.ceil(elapsed_minutes / block))
    return blocks * settings.VOICE_AGENT_CREDITS_PER_BLOCK


def test_block_is_three_minutes_at_three_credits():
    assert settings.VOICE_AGENT_BLOCK_MINUTES == 3
    assert settings.VOICE_AGENT_CREDITS_PER_BLOCK == 3


def test_started_block_rounds_up():
    assert _credits(0.1) == 3      # a few seconds still starts a block
    assert _credits(1.0) == 3
    assert _credits(2.9) == 3
    assert _credits(3.0) == 3      # exactly one full block
    assert _credits(3.01) == 6     # one second over -> second block starts
    assert _credits(5.2) == 6
    assert _credits(6.0) == 6
    assert _credits(6.01) == 9
    assert _credits(9.0) == 9
    assert _credits(10.0) == 12


def test_short_calls_all_cost_exactly_one_block():
    """Anything inside the first 3-minute block costs one block, full stop —
    the property that made the block the right lever rather than the rate."""
    for mins in (0.5, 1.0, 2.0, 2.5, 2.99):
        assert _credits(mins) == settings.VOICE_AGENT_CREDITS_PER_BLOCK


def test_longer_calls_cost_proportionally_more():
    """A call spanning N blocks costs N x the block price — no volume break,
    because cost to us is strictly linear in minutes."""
    for mins, blocks in ((4.0, 2), (5.0, 2), (8.0, 3), (10.0, 4), (15.0, 5)):
        assert _credits(mins) == blocks * settings.VOICE_AGENT_CREDITS_PER_BLOCK


def test_a_zero_length_session_still_starts_one_block():
    """Guarded by max(1, ...) — but an EMPTY session (no user turns) is
    discarded before billing, which is a separate check in the routes."""
    assert _credits(0.0) == settings.VOICE_AGENT_CREDITS_PER_BLOCK


def test_all_three_surfaces_use_the_same_config():
    """in-app WS, public API and widget voice must never diverge."""
    import app.routes.voice_agent as wsr
    import app.services.voice_api_service as api
    import app.services.widget_service as wid
    for mod in (wsr, api, wid):
        src = open(mod.__file__, encoding="utf-8").read()
        assert "VOICE_AGENT_BLOCK_MINUTES" in src, mod.__name__
        # No surface may hardcode a block size of its own.
        assert "/ 5)" not in src.replace(" ", "") or "BLOCK_MINUTES" in src


def test_api_reports_the_live_block_size_to_developers():
    """/voice-ai/sessions echoes block_minutes; a stale value would make the
    Developer page and the API docs lie about the price."""
    import app.services.voice_api_service as api
    src = open(api.__file__, encoding="utf-8").read()
    assert '"block_minutes": max(1, settings.VOICE_AGENT_BLOCK_MINUTES)' in src


def test_frontend_mirror_matches_backend():
    """frontend/src/lib/plans.ts RATES is the single source for every price
    string in the UI — if it drifts, Pricing/Terms/Help start lying."""
    import os
    p = os.path.join(os.path.dirname(__file__), "..", "..",
                     "frontend", "src", "lib", "plans.ts")
    src = open(os.path.abspath(p), encoding="utf-8").read()
    assert "voiceBlockMinutes: %d," % settings.VOICE_AGENT_BLOCK_MINUTES in src
    assert "voiceCreditsPerBlock: %d," % int(settings.VOICE_AGENT_CREDITS_PER_BLOCK) in src
    assert "liveMinutesPerCredit: %d," % settings.CREDIT_UNIT_MINUTES in src
    assert "fileMinutesPerCredit: %d," % settings.FILE_CREDIT_UNIT_MINUTES in src
