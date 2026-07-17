"""Tests for the per-user task index (user_tasks:{user_id}).

The index makes per-user task queries O(own tasks) instead of a full task:*
keyspace SCAN (the old pattern, copy-pasted at 13 call sites). Covered here:

  - register_user_task adds to the set (and is a no-op without a user_id)
  - iter_user_task_hashes reads via the index, decodes bytes, self-heals
    stale members, and falls back to a one-time backfill scan for accounts
    that predate the index
  - iter_task_hashes (the shared global iterator) skips sub-keys and
    Celery-internal keys
  - get_user_active_task_count counts only this user's pending/processing
"""
import fakeredis
import pytest

import app.services.redis_service as rs
import app.services.transcription_service as ts


@pytest.fixture
def r(monkeypatch):
    """Binary fakeredis (mirrors prod: redis.from_url without decode_responses)."""
    client = fakeredis.FakeStrictRedis()
    monkeypatch.setattr(rs, "get_redis_client", lambda: client)
    return client


def _mk_task(client, task_id, user_id="", status="completed", register=True):
    client.hset(f"task:{task_id}", mapping={
        "status": status, "user_id": user_id, "source_name": f"src-{task_id}",
    })
    if register and user_id:
        rs.register_user_task(client, user_id, task_id)


# ── register_user_task ─────────────────────────────────────────────────

def test_register_adds_member_and_ttl(r):
    rs.register_user_task(r, "u1", "t1")
    assert r.sismember("user_tasks:u1", "t1")
    assert r.ttl("user_tasks:u1") > 0


def test_register_without_user_id_is_noop(r):
    rs.register_user_task(r, None, "t1")
    rs.register_user_task(r, "", "t1")
    assert not r.exists("user_tasks:")


# ── iter_user_task_hashes ──────────────────────────────────────────────

def test_iter_user_tasks_returns_only_own_tasks_decoded(r):
    _mk_task(r, "mine-1", user_id="u1")
    _mk_task(r, "mine-2", user_id="u1", status="processing")
    _mk_task(r, "theirs", user_id="u2")

    got = dict(rs.iter_user_task_hashes("u1"))
    assert set(got) == {"mine-1", "mine-2"}
    # fields decoded to str (prod client is binary)
    assert got["mine-1"]["source_name"] == "src-mine-1"
    assert got["mine-2"]["status"] == "processing"


def test_iter_user_tasks_self_heals_expired_members(r):
    _mk_task(r, "alive", user_id="u1")
    rs.register_user_task(r, "u1", "ghost")  # member with no task hash

    got = dict(rs.iter_user_task_hashes("u1"))
    assert set(got) == {"alive"}
    # the dead member was pruned from the index
    assert not r.sismember("user_tasks:u1", "ghost")


def test_iter_user_tasks_backfills_pre_index_accounts(r):
    # Account predates the index: task hash exists, no user_tasks set.
    _mk_task(r, "old-task", user_id="u1", register=False)
    assert not r.exists("user_tasks:u1")

    got = dict(rs.iter_user_task_hashes("u1"))
    assert set(got) == {"old-task"}
    # backfilled: the next call takes the fast path
    assert r.sismember("user_tasks:u1", "old-task")


def test_iter_user_tasks_taskless_user_marks_and_skips_rescan(r):
    _mk_task(r, "someone-elses", user_id="u2")
    assert list(rs.iter_user_task_hashes("u1")) == []
    # a placeholder set exists so repeat calls don't re-scan the keyspace
    assert r.exists("user_tasks:u1")
    assert list(rs.iter_user_task_hashes("u1")) == []


# ── iter_task_hashes (global) ──────────────────────────────────────────

def test_iter_task_hashes_skips_subkeys_and_celery_keys(r):
    _mk_task(r, "real", user_id="u1")
    r.hset("task:real:generated:card", mapping={"x": "1"})
    r.hset("task:real:analysis", mapping={"x": "1"})
    r.set("task:celery@worker1", "meta")  # non-hash + '@'

    got = dict(rs.iter_task_hashes())
    assert set(got) == {"real"}


# ── get_user_active_task_count (the concurrency gate) ──────────────────

def test_active_count_uses_index_and_filters_status(r):
    _mk_task(r, "p1", user_id="u1", status="pending")
    _mk_task(r, "p2", user_id="u1", status="processing")
    _mk_task(r, "done", user_id="u1", status="completed")
    _mk_task(r, "other", user_id="u2", status="pending")

    assert ts.get_user_active_task_count("u1") == 2
    assert ts.get_user_active_task_count("u2") == 1


def test_active_count_fails_open_on_redis_error(monkeypatch):
    def boom():
        raise ConnectionError("redis down")
    monkeypatch.setattr(rs, "get_redis_client", boom)
    assert ts.get_user_active_task_count("u1") == 0
