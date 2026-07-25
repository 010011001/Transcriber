"""Unit tests for the AssemblyAI live-session key pool.

The pool is a process-wide singleton driven by env vars, so each test resets
the singleton and points the env at a known set of fake keys.
"""
import pytest

import app.services.assemblyai_key_pool as akp
from app.services.assemblyai_key_pool import AssemblyAIKeyPool


@pytest.fixture
def fresh_pool(monkeypatch):
    """Return a factory that builds a fresh pool from a given list of keys."""
    def _make(keys):
        # Reset the singleton so __init__ re-reads env.
        AssemblyAIKeyPool._instance = None
        # Clear any real numbered keys and the legacy setting.
        for i in range(1, 11):
            monkeypatch.delenv(f"ASSEMBLYAI_KEY_{i}", raising=False)
        for i, k in enumerate(keys, start=1):
            monkeypatch.setenv(f"ASSEMBLYAI_KEY_{i}", k)
        # Neutralize the legacy fallback so it doesn't add an extra key.
        import app.services.assemblyai_key_pool as mod
        monkeypatch.setattr(mod.settings, "ASSEMBLYAI_API_KEY", "", raising=False)
        return AssemblyAIKeyPool()
    yield _make
    # Tear down: drop the singleton so other tests aren't affected.
    AssemblyAIKeyPool._instance = None


def test_loads_keys_from_env(fresh_pool):
    pool = fresh_pool(["a", "b", "c"])
    assert pool.key_count() == 3


def test_dedupes_keys(fresh_pool):
    pool = fresh_pool(["a", "a", "b"])
    assert pool.key_count() == 2


def test_legacy_fallback_used_when_no_numbered_keys(monkeypatch):
    AssemblyAIKeyPool._instance = None
    for i in range(1, 11):
        monkeypatch.delenv(f"ASSEMBLYAI_KEY_{i}", raising=False)
    import app.services.assemblyai_key_pool as mod
    monkeypatch.setattr(mod.settings, "ASSEMBLYAI_API_KEY", "legacy-key", raising=False)
    pool = AssemblyAIKeyPool()
    key, label = pool.acquire_key()
    assert key == "legacy-key"
    assert label == "aai_key_legacy"
    AssemblyAIKeyPool._instance = None


def test_acquire_spreads_least_loaded(fresh_pool):
    pool = fresh_pool(["a", "b", "c"])
    # First three acquires should land on three distinct keys.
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


def test_release_floors_at_zero(fresh_pool):
    pool = fresh_pool(["a"])
    _, label = pool.acquire_key()
    pool.release_key(label)
    pool.release_key(label)  # extra release must not go negative
    # Still acquirable.
    key, _ = pool.acquire_key()
    assert key == "a"


def test_report_auth_failure_removes_key_until_cooldown(fresh_pool):
    pool = fresh_pool(["a", "b"])
    # Cool key "a" (find its label first).
    k, label = pool.acquire_key()
    pool.release_key(label)
    pool.report_auth_failure(label, cooldown_seconds=999)
    # Now every acquire should avoid the cooled key.
    for _ in range(5):
        got_key, _ = pool.acquire_key()
        assert got_key != k


def test_raises_when_all_keys_cooling(fresh_pool):
    pool = fresh_pool(["a"])
    _, label = pool.acquire_key()
    pool.release_key(label)
    pool.report_auth_failure(label, cooldown_seconds=999)
    with pytest.raises(RuntimeError):
        pool.acquire_key()


def test_per_key_cap_rejects_when_full(fresh_pool, monkeypatch):
    """A key already at max_concurrent_per_key is not handed out again; when the
    only key is full the pool raises instead of overshooting the provider limit."""
    import app.services.assemblyai_key_pool as mod
    monkeypatch.setattr(mod.settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 2, raising=False)
    pool = fresh_pool(["a"])  # single key, cap 2
    pool.acquire_key()  # a -> 1
    pool.acquire_key()  # a -> 2 (full)
    with pytest.raises(RuntimeError):
        pool.acquire_key()


def test_per_key_cap_spreads_then_refuses(fresh_pool, monkeypatch):
    """With cap 1 across two keys, two acquires land on distinct keys and a
    third is refused (global ceiling = keys × cap)."""
    import app.services.assemblyai_key_pool as mod
    monkeypatch.setattr(mod.settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 1, raising=False)
    pool = fresh_pool(["a", "b"])
    got = {pool.acquire_key()[0], pool.acquire_key()[0]}
    assert got == {"a", "b"}
    with pytest.raises(RuntimeError):
        pool.acquire_key()


def test_raises_when_no_keys_configured(monkeypatch):
    AssemblyAIKeyPool._instance = None
    for i in range(1, 11):
        monkeypatch.delenv(f"ASSEMBLYAI_KEY_{i}", raising=False)
    import app.services.assemblyai_key_pool as mod
    monkeypatch.setattr(mod.settings, "ASSEMBLYAI_API_KEY", "", raising=False)
    pool = AssemblyAIKeyPool()
    with pytest.raises(RuntimeError):
        pool.acquire_key()
    AssemblyAIKeyPool._instance = None
