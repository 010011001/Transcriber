"""Unit tests for the AssemblyAI live-session key pool.

The pool is a per-process singleton driven by env vars, but its occupancy and
cooldown state live in REDIS so that all uvicorn workers share one tally. Each
test therefore resets the singleton AND flushes the fake Redis, so no state
leaks between cases.

The cross-process tests below are the regression guard for the 2026-07-26 bug:
with per-process counters, four workers each believed they could put
ASSEMBLYAI_MAX_CONCURRENT_PER_KEY sessions on every key, so the true per-key
ceiling was 4x the intended one.
"""
import time

import fakeredis
import pytest

import app.services.assemblyai_key_pool as akp
from app.services.assemblyai_key_pool import AssemblyAIKeyPool


@pytest.fixture
def shared_redis(monkeypatch):
    """One fake Redis standing in for the real one every worker shares."""
    fake = fakeredis.FakeStrictRedis()
    import app.services.redis_service as rs
    monkeypatch.setattr(rs, "get_redis_client", lambda: fake)
    return fake


@pytest.fixture
def fresh_pool(monkeypatch, shared_redis):
    """Factory building a fresh pool from a given list of keys.

    Calling it twice yields two DISTINCT pool objects backed by the same Redis
    — the test stand-in for two uvicorn workers.
    """
    def _make(keys):
        # Reset the singleton so __init__ re-reads env and we get a new object.
        AssemblyAIKeyPool._instance = None
        for i in range(1, 11):
            monkeypatch.delenv(f"ASSEMBLYAI_KEY_{i}", raising=False)
        for i, k in enumerate(keys, start=1):
            monkeypatch.setenv(f"ASSEMBLYAI_KEY_{i}", k)
        # Neutralize the legacy fallback so it doesn't add an extra key.
        monkeypatch.setattr(akp.settings, "ASSEMBLYAI_API_KEY", "", raising=False)
        return AssemblyAIKeyPool()
    yield _make
    AssemblyAIKeyPool._instance = None


# ── Key loading ───────────────────────────────────────────────────────────

def test_loads_keys_from_env(fresh_pool):
    pool = fresh_pool(["a", "b", "c"])
    assert pool.key_count() == 3


def test_dedupes_keys(fresh_pool):
    pool = fresh_pool(["a", "a", "b"])
    assert pool.key_count() == 2


def test_legacy_fallback_used_when_no_numbered_keys(monkeypatch, shared_redis):
    AssemblyAIKeyPool._instance = None
    for i in range(1, 11):
        monkeypatch.delenv(f"ASSEMBLYAI_KEY_{i}", raising=False)
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_API_KEY", "legacy-key", raising=False)
    pool = AssemblyAIKeyPool()
    key, lease = pool.acquire_key()
    assert key == "legacy-key"
    # The second element is an OPAQUE lease handle, not a bare label — but it
    # still carries the label so diagnostics/reporting can resolve the key.
    assert lease.startswith("aai_key_legacy")
    AssemblyAIKeyPool._instance = None


def test_raises_when_no_keys_configured(monkeypatch, shared_redis):
    AssemblyAIKeyPool._instance = None
    for i in range(1, 11):
        monkeypatch.delenv(f"ASSEMBLYAI_KEY_{i}", raising=False)
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_API_KEY", "", raising=False)
    pool = AssemblyAIKeyPool()
    with pytest.raises(RuntimeError):
        pool.acquire_key()
    AssemblyAIKeyPool._instance = None


# ── Distribution + release ────────────────────────────────────────────────

def test_acquire_spreads_least_loaded(fresh_pool):
    pool = fresh_pool(["a", "b", "c"])
    got = {pool.acquire_key()[0] for _ in range(3)}
    assert got == {"a", "b", "c"}


def test_fourth_acquire_lands_on_released_key(fresh_pool):
    pool = fresh_pool(["a", "b", "c"])
    k1, l1 = pool.acquire_key()  # a (0->1)
    pool.acquire_key()           # b
    pool.acquire_key()           # c  → all at 1
    pool.release_key(l1)         # k1 back to 0
    k4, _ = pool.acquire_key()   # least-loaded is k1 again
    assert k4 == k1


def test_release_is_idempotent(fresh_pool):
    """A double release (or a release of an already-expired lease) must not
    free a slot that was never held."""
    pool = fresh_pool(["a"])
    _, lease = pool.acquire_key()
    pool.release_key(lease)
    pool.release_key(lease)  # extra release must not create phantom capacity
    assert pool.stats()["total_active"] == 0
    key, _ = pool.acquire_key()
    assert key == "a"


# ── Per-key cap ───────────────────────────────────────────────────────────

def test_per_key_cap_rejects_when_full(fresh_pool, monkeypatch):
    """A key already at max_concurrent_per_key is not handed out again; when the
    only key is full the pool raises instead of overshooting the provider limit."""
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 2, raising=False)
    pool = fresh_pool(["a"])  # single key, cap 2
    pool.acquire_key()  # a -> 1
    pool.acquire_key()  # a -> 2 (full)
    with pytest.raises(RuntimeError):
        pool.acquire_key()


def test_per_key_cap_spreads_then_refuses(fresh_pool, monkeypatch):
    """With cap 1 across two keys, two acquires land on distinct keys and a
    third is refused (global ceiling = keys × cap)."""
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 1, raising=False)
    pool = fresh_pool(["a", "b"])
    got = {pool.acquire_key()[0], pool.acquire_key()[0]}
    assert got == {"a", "b"}
    with pytest.raises(RuntimeError):
        pool.acquire_key()


# ── Cooldown ──────────────────────────────────────────────────────────────

def test_report_auth_failure_removes_key_until_cooldown(fresh_pool):
    pool = fresh_pool(["a", "b"])
    k, lease = pool.acquire_key()
    pool.release_key(lease)
    pool.report_auth_failure(lease, cooldown_seconds=999)
    for _ in range(5):
        got_key, _ = pool.acquire_key()
        assert got_key != k


def test_raises_when_all_keys_cooling(fresh_pool):
    pool = fresh_pool(["a"])
    _, lease = pool.acquire_key()
    pool.release_key(lease)
    pool.report_auth_failure(lease, cooldown_seconds=999)
    with pytest.raises(RuntimeError):
        pool.acquire_key()


# ── Cross-process behaviour (the 2026-07-26 regression guard) ─────────────

def test_two_workers_share_one_per_key_count(fresh_pool, monkeypatch):
    """THE regression test.

    Two pool objects = two uvicorn workers. With a single key capped at 2, the
    pair must be able to acquire 2 slots BETWEEN them — not 2 each. Under the
    old per-process counters this test would hand out 4.
    """
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 2, raising=False)
    worker_a = fresh_pool(["a"])
    worker_b = fresh_pool(["a"])
    assert worker_a is not worker_b  # genuinely separate objects

    worker_a.acquire_key()
    worker_b.acquire_key()  # shared count now 2/2

    with pytest.raises(RuntimeError):
        worker_a.acquire_key()
    with pytest.raises(RuntimeError):
        worker_b.acquire_key()


def test_workers_do_not_converge_on_the_same_key(fresh_pool, monkeypatch):
    """Least-loaded must be computed from the SHARED tally, so alternating
    workers spread across keys instead of both picking key 1."""
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 5, raising=False)
    worker_a = fresh_pool(["a", "b", "c"])
    worker_b = fresh_pool(["a", "b", "c"])

    got = {
        worker_a.acquire_key()[0],
        worker_b.acquire_key()[0],
        worker_a.acquire_key()[0],
    }
    assert got == {"a", "b", "c"}


def test_cooldown_is_visible_to_other_workers(fresh_pool):
    """A key cooled by one worker must drop out of rotation for ALL of them —
    otherwise three workers keep hammering a key the fourth knows is limited."""
    worker_a = fresh_pool(["a", "b"])
    worker_b = fresh_pool(["a", "b"])

    k, lease = worker_a.acquire_key()
    worker_a.release_key(lease)
    worker_a.report_auth_failure(lease, cooldown_seconds=999)

    for _ in range(5):
        assert worker_b.acquire_key()[0] != k


def test_global_capacity_shared_across_workers(fresh_pool, monkeypatch):
    """Total concurrent streams across every worker == keys × cap, exactly."""
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 2, raising=False)
    workers = [fresh_pool(["a", "b"]) for _ in range(4)]

    acquired = 0
    for _ in range(20):
        for w in workers:
            try:
                w.acquire_key()
                acquired += 1
            except RuntimeError:
                pass
    assert acquired == 4  # 2 keys × cap 2 — NOT 4 workers × 4
    assert workers[0].stats()["total_active"] == 4


# ── Leak recovery ─────────────────────────────────────────────────────────

def test_expired_lease_is_reclaimed(fresh_pool, monkeypatch, shared_redis):
    """A crashed worker's slot self-heals: leases past their expiry are purged
    on the next acquire rather than held forever."""
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 1, raising=False)
    pool = fresh_pool(["a"])
    pool.acquire_key()
    with pytest.raises(RuntimeError):
        pool.acquire_key()  # full

    # Simulate the holder crashing long ago: rewrite the lease expiry to the past.
    skey = pool._sessions_key("aai_key_1")
    for member in shared_redis.zrange(skey, 0, -1):
        shared_redis.zadd(skey, {member: time.time() - 1})

    key, _ = pool.acquire_key()  # purged, slot reusable
    assert key == "a"


def test_touch_lease_extends_but_never_resurrects(fresh_pool, shared_redis):
    """touch_lease refreshes a live lease; a released lease must NOT come back."""
    pool = fresh_pool(["a"])
    _, lease = pool.acquire_key()
    pool.touch_lease(lease)
    assert pool.stats()["total_active"] == 1

    pool.release_key(lease)
    pool.touch_lease(lease)  # XX flag: must not re-add
    assert pool.stats()["total_active"] == 0


# ── Capacity arithmetic ───────────────────────────────────────────────────

def test_capacity_math(fresh_pool, monkeypatch):
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 5, raising=False)
    pool = fresh_pool(["a", "b", "c", "d", "e"])
    assert pool.global_capacity() == 25
    # One key reserved so a single 120s cooldown can't tip the platform over.
    assert pool.safe_capacity() == 20


def test_safe_capacity_degenerates_gracefully_for_one_key(fresh_pool, monkeypatch):
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 5, raising=False)
    pool = fresh_pool(["a"])
    assert pool.safe_capacity() == pool.global_capacity() == 5


def test_configured_caps_fit_the_safe_ceiling(fresh_pool, monkeypatch):
    """Guards the operational invariant the config comment states: the two
    admission caps together must not exceed what survives one key cooling."""
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 5, raising=False)
    pool = fresh_pool(["a", "b", "c", "d", "e"])
    total = akp.settings.MAX_LIVE_SESSIONS + akp.settings.MAX_VOICE_SESSIONS
    assert total <= pool.safe_capacity(), (
        f"MAX_LIVE_SESSIONS + MAX_VOICE_SESSIONS = {total} exceeds the safe "
        f"ceiling {pool.safe_capacity()} for 5 keys"
    )


# ── Fail-open ─────────────────────────────────────────────────────────────

def test_falls_back_to_local_counting_when_redis_is_down(monkeypatch):
    """A Redis outage must never stop transcription — the pool degrades to
    per-process counting rather than refusing every session."""
    AssemblyAIKeyPool._instance = None
    for i in range(1, 11):
        monkeypatch.delenv(f"ASSEMBLYAI_KEY_{i}", raising=False)
    monkeypatch.setenv("ASSEMBLYAI_KEY_1", "a")
    monkeypatch.setattr(akp.settings, "ASSEMBLYAI_API_KEY", "", raising=False)

    import app.services.redis_service as rs

    def _boom():
        raise ConnectionError("redis is down")

    monkeypatch.setattr(rs, "get_redis_client", _boom)

    pool = AssemblyAIKeyPool()
    key, lease = pool.acquire_key()
    assert key == "a"
    assert pool.stats()["backend"] == "local-fallback"
    pool.release_key(lease)  # must not raise
    AssemblyAIKeyPool._instance = None
