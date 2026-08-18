"""A live session must be finalized (and refunded) at most once.

THE BUG THESE GUARD (found 2026-08-18)
--------------------------------------
finalize_session had no idempotency guard, and sweep_stale_live_sessions
accepts status 'stopping' — the very state finalize_session sets while it is
running. Two sweeps also overlap whenever one pass outlasts its 60s beat.
Finalizing twice refunds an empty session's credits twice (minting credits from
nothing) and decrements the active-session counter twice.

abort_session shares the guard because it refunds too, and the stop-orphaned
route calls it as a fallback whenever finalize raises.
"""
import threading
import time

import pytest

from app.services import live_transcription_service as lts


@pytest.fixture
def live_redis(monkeypatch):
    """live_transcription_service holds a direct `from ... import
    get_redis_client` reference, so the autouse conftest patch of the module
    attribute does not reach it. Patch the name it actually calls — same
    approach as tests/unit/test_live_stale_sweep.py."""
    import fakeredis
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(lts, "get_redis_client", lambda: r)
    return r


@pytest.fixture
def session(live_redis, monkeypatch):
    """A recording session with 4 credits spent and no segments (so the
    empty-session refund path runs)."""
    refunds = []
    monkeypatch.setattr(
        lts, "refund_single_credit",
        lambda uid, ct, count=1: refunds.append((uid, ct, count)),
    )
    monkeypatch.setattr(lts, "refund_ai_mode_surcharge", lambda *a, **k: None)

    sid = "sess-1"
    live_redis.hset(f"{lts.SESSION_PREFIX}{sid}", mapping={
        "user_id": "u-1", "started_at": str(time.time() - 120),
        "credits_consumed": "4", "credit_type": "addon",
        "status": "recording", "coach_mode": "off", "minutes_per_credit": "2",
    })
    live_redis.set(lts.ACTIVE_COUNT_KEY, "1")
    return sid, refunds


def test_two_concurrent_finalizes_refund_once(session, live_redis):
    """The WS handler and the stale sweeper, at the same moment.

    The loser is refused by whichever protection it reaches first — the SETNX
    guard, or (if the winner already finished) the session keys being gone.
    Both are ProcessingError and both are correct; asserting on which one it
    was would just be asserting on thread scheduling. What must hold is that
    the work happens once.
    """
    from app.services.exceptions import ProcessingError

    sid, refunds = session
    outcomes = []

    def finalize():
        try:
            lts.finalize_session(sid)
            outcomes.append("ok")
        except ProcessingError:
            outcomes.append("refused")

    threads = [threading.Thread(target=finalize) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(outcomes) == ["ok", "refused"], "exactly one caller may finalize"
    assert refunds == [("u-1", "addon", 4)], "an empty session must refund once"
    assert int(live_redis.get(lts.ACTIVE_COUNT_KEY)) == 0, (
        "the active-session counter must be decremented once, not twice"
    )


def test_a_second_finalize_later_is_refused(session):
    """Sequentially, the first pass has already deleted the session keys, so
    the second is refused as 'not found' rather than by the guard. Either way
    the invariant is the same: it must not refund a second time.
    (AlreadyFinalizedError subclasses ProcessingError, so this covers both.)"""
    from app.services.exceptions import ProcessingError

    sid, refunds = session
    lts.finalize_session(sid)
    with pytest.raises(ProcessingError):
        lts.finalize_session(sid)
    assert len(refunds) == 1


def test_abort_after_finalize_does_not_refund_again(session):
    """The stop-orphaned route aborts whenever finalize raises — including
    when it raised *because* another caller already finalized."""
    sid, refunds = session
    lts.finalize_session(sid)
    lts.abort_session(sid)
    assert len(refunds) == 1


def test_two_aborts_refund_once(live_redis, monkeypatch):
    refunds = []
    monkeypatch.setattr(
        lts, "refund_single_credit",
        lambda uid, ct, count=1: refunds.append((uid, ct, count)),
    )
    monkeypatch.setattr(lts, "refund_ai_mode_surcharge", lambda *a, **k: None)

    sid = "sess-2"
    live_redis.hset(f"{lts.SESSION_PREFIX}{sid}", mapping={
        "user_id": "u-1", "started_at": str(time.time()), "credits_consumed": "1",
        "credit_type": "addon", "status": "recording", "coach_mode": "off",
        "minutes_per_credit": "2",
    })
    live_redis.set(lts.ACTIVE_COUNT_KEY, "1")

    lts.abort_session(sid)
    lts.abort_session(sid)

    assert len(refunds) == 1


def test_the_sweeper_treats_a_duplicate_as_normal(session, monkeypatch):
    """AlreadyFinalizedError is an expected outcome for the sweep, not a
    failure worth logging as one."""
    sid, _ = session
    lts.finalize_session(sid)  # claim the guard first

    warnings = []
    monkeypatch.setattr(lts.logger, "warning", lambda msg, *a: warnings.append(msg))

    lts.sweep_stale_live_sessions()

    assert not any("Failed to finalize" in str(w) for w in warnings)
