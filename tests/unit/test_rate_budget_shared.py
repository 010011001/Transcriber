"""Provider rate limits must be counted once across ALL processes.

THE BUG THESE GUARD (found 2026-08-18)
--------------------------------------
GroqKeyPool/OllamaKeyPool enforced their per-key caps with instance attributes
under a `threading.Lock`. We do not run one process: docker-compose starts
`uvicorn --workers 4` plus worker-1..8, so twelve independent singletons each
believed it owned the whole budget. GROQ_RPM_LIMIT=18 (Groq's hard limit is
~20/min) permitted ~216/min; GROQ_RPD_LIMIT=1900 permitted ~22,800 against a
2,000 cap. The counters also reset to zero on every deploy.

assemblyai_key_pool.py was rewritten in 2026-07-26 for exactly this reason and
documents it; the RPM pools were left behind. app/services/rate_budget.py is
the shared counter they now use.
"""
import os

import pytest

from app.services import rate_budget


@pytest.fixture
def budget_base():
    return "test:budget:key_1"


def test_a_window_admits_exactly_its_limit(budget_base):
    windows = rate_budget.minute_and_day_windows(rpm=3, rpd=100)
    assert [rate_budget.claim(budget_base, windows) for _ in range(5)] == [
        True, True, True, False, False,
    ]


def test_a_refused_claim_consumes_nothing(budget_base):
    """A claim that trips the minute cap must not silently eat day budget —
    otherwise a busy minute burns the daily allowance."""
    windows = rate_budget.minute_and_day_windows(rpm=1, rpd=100)
    rate_budget.claim(budget_base, windows)          # uses the single RPM slot
    for _ in range(10):
        assert rate_budget.claim(budget_base, windows) is False

    minute_used, day_used = rate_budget.usage(budget_base, windows)
    assert minute_used == 1
    assert day_used == 1, "rejected claims must be rolled back out of the day window"


def test_the_daily_cap_is_enforced_too(budget_base):
    windows = rate_budget.minute_and_day_windows(rpm=1000, rpd=2)
    assert [rate_budget.claim(budget_base, windows) for _ in range(4)] == [
        True, True, False, False,
    ]


def test_separate_keys_have_separate_budgets():
    windows = rate_budget.minute_and_day_windows(rpm=1, rpd=10)
    assert rate_budget.claim("test:budget:key_a", windows) is True
    assert rate_budget.claim("test:budget:key_b", windows) is True


def test_a_cooldown_is_visible_to_every_process(budget_base):
    assert rate_budget.is_cooling(budget_base) is False
    rate_budget.set_cooldown(budget_base, 60)
    assert rate_budget.is_cooling(budget_base) is True


def test_redis_being_down_returns_none_so_callers_fall_back(monkeypatch, budget_base):
    """Fail-open: a Redis hiccup must never stop all transcription."""
    def boom():
        raise RuntimeError("redis down")

    monkeypatch.setattr(rate_budget, "_client", boom)
    windows = rate_budget.minute_and_day_windows(rpm=1, rpd=1)
    assert rate_budget.claim(budget_base, windows) is None
    assert rate_budget.is_cooling(budget_base) is None
    assert rate_budget.usage(budget_base, windows) is None


# ── the pool itself, driven as twelve separate processes ──────────────────

@pytest.fixture
def single_key_pool_factory(monkeypatch):
    """Build GroqKeyPool instances that each behave like a fresh process.

    .env supplies the real numbered key pool, which would spread the load
    across ~10 keys and hide the per-key cap; strip it down to one.
    """
    import app.services.groq_key_pool as gkp
    from app.config import settings

    for i in range(1, 17):
        monkeypatch.delenv(f"GROQ_API_KEY_{i}", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test-single-key")
    monkeypatch.setattr(settings, "GROQ_RPM_LIMIT", 18)
    monkeypatch.setattr(settings, "GROQ_RPD_LIMIT", 1900)

    created = []

    def make():
        gkp.GroqKeyPool._instance = None
        pool = gkp.GroqKeyPool()
        created.append(pool)
        return pool

    yield make
    gkp.GroqKeyPool._instance = None  # don't leak a stubbed singleton


def test_twelve_processes_share_one_per_key_budget(single_key_pool_factory):
    from app.config import settings

    pools = [single_key_pool_factory() for _ in range(12)]
    assert len(pools[0]._keys) == 1

    granted = 0
    for _ in range(30):
        for pool in pools:
            try:
                pool.acquire_key(max_wait=0)
                granted += 1
            except RuntimeError:
                pass

    assert granted == settings.GROQ_RPM_LIMIT, (
        f"12 processes granted {granted} requests against a per-key cap of "
        f"{settings.GROQ_RPM_LIMIT} — the budget is being counted per process again"
    )


def test_one_process_cooling_a_key_stops_the_others(single_key_pool_factory):
    pools = [single_key_pool_factory() for _ in range(4)]
    pools[0].report_429("gsk-test-single-key", cooldown_seconds=60)

    with pytest.raises(RuntimeError):
        pools[3].acquire_key(max_wait=0)
