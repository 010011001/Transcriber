"""The stranded-upload write-off must be sized to the file, not flat.

WHY (incident 2026-08-24, "Sale Force.mp4")
-------------------------------------------
A user started an upload at 15:10:25. /r2/init returned 200, the presigned URL
was good for an hour, and then their browser stopped talking to us entirely at
15:18:06 — mid-upload, with the file never reaching R2. Nothing told the
server, so the job sat looking healthy until the sweeper wrote it off at
17:10:40 — two hours of spinner, then a message that cannot say why.

A flat 2h was wrong in BOTH directions:
  - far too patient for a small file (nothing to wait for)
  - and not patient enough for the largest upload the product allows: 1 GB at
    64 KB/s is ~4.5h, so the "deliberately conservative" value was quietly the
    aggressive one at the top end.

Sweeping early is recoverable — /r2/finalize does not inspect task status, so
an upload that lands after being written off still processes. That is what
makes the 15-minute floor safe.
"""
import time

import pytest

from app.services import upload_sweeper as sweeper
from app.services.upload_sweeper import timeout_for_upload

MB = 1024 * 1024
DEFAULT = 2 * 3600


class TestTimeoutSizing:
    def test_a_missing_size_keeps_the_old_flat_timeout(self):
        """Tasks created before upload_bytes existed must not change behaviour."""
        assert timeout_for_upload(None, DEFAULT) == DEFAULT
        assert timeout_for_upload("", DEFAULT) == DEFAULT

    @pytest.mark.parametrize("junk", ["abc", "1.5.2", "-1", "0", [], {}])
    def test_unusable_sizes_fall_back_rather_than_guess(self, junk):
        assert timeout_for_upload(junk, DEFAULT) == DEFAULT

    def test_a_small_file_waits_the_floor_not_two_hours(self):
        """The incident case: a modest file should not hold a spinner for 2h."""
        assert timeout_for_upload(6 * MB, DEFAULT) == sweeper.STRANDED_MIN_SEC
        assert sweeper.STRANDED_MIN_SEC < DEFAULT

    def test_a_big_file_gets_MORE_patience_than_the_old_flat_value(self):
        """1 GB at a bad-line 64 KB/s takes longer than 2h — the old flat
        timeout would have failed a legitimately slow upload."""
        assert timeout_for_upload(1024 * MB, DEFAULT) > DEFAULT

    def test_the_ceiling_is_respected(self):
        assert timeout_for_upload(50 * 1024 * MB, DEFAULT) == sweeper.STRANDED_MAX_SEC

    def test_patience_increases_with_size(self):
        sizes = [10 * MB, 100 * MB, 400 * MB, 1024 * MB]
        waits = [timeout_for_upload(s, DEFAULT) for s in sizes]
        assert waits == sorted(waits), "a bigger file must never get less patience"

    def test_string_sizes_from_redis_are_accepted(self):
        """Redis hands everything back as strings/bytes."""
        assert timeout_for_upload(str(1024 * MB), DEFAULT) == \
               timeout_for_upload(1024 * MB, DEFAULT)


class TestSweepUsesTheSizedTimeout:
    def _pending_upload(self, redis, task_id, age_sec, size_bytes=None):
        mapping = {
            "status": "pending", "step": "uploading",
            "created_at": str(time.time() - age_sec),
            "source_name": f"{task_id}.mp4", "user_id": "u-1",
        }
        if size_bytes is not None:
            mapping["upload_bytes"] = str(size_bytes)
        redis.hset(f"task:{task_id}", mapping=mapping)

    def test_a_small_upload_is_swept_well_before_two_hours(self, fake_redis):
        self._pending_upload(fake_redis, "small", age_sec=20 * 60, size_bytes=6 * MB)
        assert sweeper.sweep_stranded_uploads() == ["small"]
        assert fake_redis.hget("task:small", b"status") in (b"failed", "failed")

    def test_that_same_upload_survived_under_the_old_flat_rule(self, fake_redis):
        """Proves the change is real: 20 minutes old was untouchable before."""
        self._pending_upload(fake_redis, "small", age_sec=20 * 60, size_bytes=6 * MB)
        assert timeout_for_upload(None, DEFAULT) > 20 * 60

    def test_a_large_upload_is_still_given_room(self, fake_redis):
        """900 MB at 90 minutes in is plausibly still uploading — leave it."""
        self._pending_upload(fake_redis, "big", age_sec=90 * 60, size_bytes=900 * MB)
        assert sweeper.sweep_stranded_uploads() == []
        assert fake_redis.hget("task:big", b"status") in (b"pending", "pending")

    def test_a_task_a_worker_owns_is_never_touched(self, fake_redis):
        fake_redis.hset("task:working", mapping={
            "status": "processing", "step": "chunk 1 of 2",
            "created_at": str(time.time() - 10 * 3600),
            "upload_bytes": str(6 * MB), "user_id": "u-1",
        })
        assert sweeper.sweep_stranded_uploads() == []

    def test_sizeless_legacy_tasks_still_use_the_flat_timeout(self, fake_redis):
        self._pending_upload(fake_redis, "legacy-young", age_sec=30 * 60)
        self._pending_upload(fake_redis, "legacy-old", age_sec=3 * 3600)
        assert sweeper.sweep_stranded_uploads() == ["legacy-old"]
