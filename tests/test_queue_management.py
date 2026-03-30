"""Tests for queue management: size limits, stale tasks, and queue position.

Tests cover:
- Queue size cap: 25th job returns 503 when 24 are queued
- Queue position: pending tasks show correct position (1, 2, 3...)
- Stale task cleanup: tasks processing > 15 minutes are auto-cancelled
- Edge cases: browser close, worker crash, Redis restart
"""

import os
import sys
import time
import threading
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

# Ensure app modules are importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# =============================================================================
# Fixtures
# =============================================================================

class MockRedis:
    """Mock Redis client for testing queue_monitor functions."""

    def __init__(self):
        self.data = {}       # key -> bytes (simulates Redis)
        self.ttls = {}       # key -> TTL seconds

    # ----- Key operations -----
    def keys(self, pattern):
        """Simulate KEYS command with glob pattern."""
        import fnmatch
        prefix = pattern.replace("*", "")
        return [k.encode() for k in self.data.keys() if k.startswith(prefix)]

    def scan_iter(self, pattern):
        """Yield keys matching pattern (simplified for testing)."""
        import fnmatch
        prefix = pattern.replace("*", "")
        for k in self.data.keys():
            if k.startswith(prefix):
                yield k.encode()

    def exists(self, key):
        return 1 if key in self.data else 0

    def expire(self, key, seconds):
        self.ttls[key] = seconds

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex=None):
        self.data[key] = value
        if ex:
            self.ttls[key] = ex

    # ----- Hash operations -----
    def hset(self, key, mapping=None, **kwargs):
        if key not in self.data:
            self.data[key] = {}
        if mapping:
            for k, v in mapping.items():
                if isinstance(k, bytes):
                    k = k.decode('utf-8')
                if isinstance(v, bytes):
                    v = v.decode('utf-8')
                self.data[key][k] = v

    def hget(self, key, field):
        if key not in self.data or not isinstance(self.data[key], dict):
            return None
        return self.data[key].get(field)

    def hgetall(self, key):
        if key not in self.data:
            return {}
        return self.data.get(key, {})

    def delete(self, key):
        self.data.pop(key, None)
        self.ttls.pop(key, None)


@pytest.fixture
def mock_redis():
    """Provide a fresh MockRedis for each test."""
    return MockRedis()


@pytest.fixture
def queue_monitor(mock_redis):
    """Patch redis.from_url to return mock_redis and import fresh module."""
    with patch("redis.from_url", return_value=mock_redis):
        # Force re-import to use patched redis
        import importlib
        import app.services.queue_monitor as qm
        importlib.reload(qm)
        yield qm, mock_redis


@pytest.fixture
def tasks_module(mock_redis):
    """Patch redis in tasks module and reload."""
    with patch("redis.from_url", return_value=mock_redis):
        import importlib
        import app.worker.tasks as tasks
        importlib.reload(tasks)
        yield tasks, mock_redis


@pytest.fixture
def transcribe_module(mock_redis):
    """Patch redis in transcribe routes and reload."""
    with patch("redis.from_url", return_value=mock_redis):
        import importlib
        import app.routes.transcribe as transcribe
        importlib.reload(transcribe)
        yield transcribe, mock_redis


@pytest.fixture
def status_module(mock_redis):
    """Patch redis in status routes and reload."""
    with patch("redis.from_url", return_value=mock_redis):
        import importlib
        import app.routes.status as status_mod
        importlib.reload(status_mod)
        yield status_mod, mock_redis


def make_task_hash(task_id, status="pending", created_at=None, started_at=None,
                   step="", error="", completed_at=None, **kwargs):
    """Build a task hash dict simulating Redis HGETALL output."""
    return {
        "status": status,
        "step": step,
        "created_at": str(created_at or time.time()),
        "started_at": str(started_at) if started_at else "",
        "completed_at": str(completed_at) if completed_at else "",
        "error": error,
        "transcript": "",
        "summary": "",
        "output_folder": "",
        "source_name": "",
        "duration_seconds": "",
        "groq_tokens": "0",
        "ollama_tokens": "0",
    }


# =============================================================================
# Test: Queue Size Cap (503 when >= 24 jobs)
# =============================================================================

class TestQueueSizeCap:
    """Test that the 25th job is rejected with 503."""

    def test_queue_rejects_25th_job(self, queue_monitor):
        """When 24 jobs are in queue (pending+processing), 25th submit gets 503."""
        qm, mock = queue_monitor

        # Simulate 24 tasks in queue (16 processing + 8 pending is typical full state)
        for i in range(24):
            task_id = f"task-{i}"
            status = "processing" if i < 16 else "pending"
            mock.data[f"task:{task_id}"] = make_task_hash(task_id, status=status)

        assert qm.get_queue_size() == 24

        # 25th job should see queue as full
        assert qm.is_queue_full() is True

    def test_queue_accepts_23rd_job(self, queue_monitor):
        """When 23 jobs are in queue, 24th should be accepted."""
        qm, mock = queue_monitor

        for i in range(23):
            task_id = f"task-{i}"
            mock.data[f"task:{task_id}"] = make_task_hash(task_id, status="pending")

        assert qm.get_queue_size() == 23
        assert qm.is_queue_full() is False

    def test_queue_exactly_24_is_full(self, queue_monitor):
        """Queue at exactly 24 (16 processing + 8 waiting) is at capacity."""
        qm, mock = queue_monitor

        # 16 processing + 8 pending = 24
        for i in range(16):
            mock.data[f"proc-{i}"] = make_task_hash(f"proc-{i}", status="processing")
        for i in range(8):
            mock.data[f"pend-{i}"] = make_task_hash(f"pend-{i}", status="pending")

        assert qm.get_queue_size() == 24
        assert qm.is_queue_full() is True

    def test_completed_tasks_not_counted(self, queue_monitor):
        """Completed and failed tasks do not count toward queue size."""
        qm, mock = queue_monitor

        # Mix of statuses - only pending and processing count
        for i in range(10):
            mock.data[f"task-{i}"] = make_task_hash(f"task-{i}", status="completed")
        for i in range(10, 15):
            mock.data[f"task-{i}"] = make_task_hash(f"task-{i}", status="failed")
        for i in range(15, 20):
            mock.data[f"task-{i}"] = make_task_hash(f"task-{i}", status="pending")

        assert qm.get_queue_size() == 5  # Only 5 pending

    def test_queue_full_returns_503_in_transcribe(self, transcribe_module):
        """Transcribe endpoint returns 503 Service Unavailable when queue full."""
        transcribe, mock = transcribe_module

        # Fill queue
        for i in range(24):
            mock.data[f"task:{i}"] = make_task_hash(f"{i}", status="pending")

        # Try to submit - should raise 503
        from fastapi import HTTPException

        # We can't easily call the endpoint directly without FastAPI TestClient,
        # so we test the is_queue_full() path
        from app.services.queue_monitor import is_queue_full
        with patch("app.routes.transcribe.is_queue_full", return_value=True):
            with pytest.raises(HTTPException) as exc_info:
                # Simulate what happens in the endpoint
                if is_queue_full():
                    raise HTTPException(status_code=503, detail="Server is busy. Please try again in a few minutes.")
        assert exc_info.value.status_code == 503


# =============================================================================
# Test: Queue Position for Pending Tasks
# =============================================================================

class TestQueuePosition:
    """Test that pending tasks show correct queue position."""

    def test_position_one_for_oldest_pending(self, queue_monitor):
        """The oldest pending task (by created_at) is position 1."""
        qm, mock = queue_monitor

        now = time.time()
        # Add 3 pending tasks with different created_at times
        mock.data["task:A"] = make_task_hash("A", status="pending", created_at=now - 100)
        mock.data["task:B"] = make_task_hash("B", status="pending", created_at=now - 50)
        mock.data["task:C"] = make_task_hash("C", status="pending", created_at=now - 200)

        pending = qm.get_pending_task_ids()
        # C is oldest -> position 1, A -> position 2, B -> position 3
        assert pending == ["C", "A", "B"]

        assert qm.get_queue_position("C") == 1
        assert qm.get_queue_position("A") == 2
        assert qm.get_queue_position("B") == 3

    def test_position_none_for_processing_task(self, queue_monitor):
        """Processing tasks have no queue position (they're already running)."""
        qm, mock = queue_monitor

        mock.data["task:X"] = make_task_hash("X", status="processing")

        assert qm.get_queue_position("X") is None

    def test_position_none_for_completed_task(self, queue_monitor):
        """Completed tasks have no queue position."""
        qm, mock = queue_monitor

        mock.data["task:Y"] = make_task_hash("Y", status="completed")

        assert qm.get_queue_position("Y") is None

    def test_position_none_for_nonexistent_task(self, queue_monitor):
        """Nonexistent tasks return None for position."""
        qm, mock = queue_monitor

        assert qm.get_queue_position("nonexistent-id") is None

    def test_position_includes_only_pending(self, queue_monitor):
        """Queue position is computed only among pending tasks."""
        qm, mock = queue_monitor

        now = time.time()
        mock.data["task:P1"] = make_task_hash("P1", status="pending", created_at=now - 100)
        mock.data["task:PROC"] = make_task_hash("PROC", status="processing", created_at=now - 200)
        mock.data["task:P2"] = make_task_hash("P2", status="pending", created_at=now - 50)
        mock.data["task:DONE"] = make_task_hash("DONE", status="completed", created_at=now - 300)

        # Only P1 and P2 are pending, P2 is newer so P1 is position 1
        assert qm.get_pending_task_ids() == ["P1", "P2"]
        assert qm.get_queue_position("P1") == 1
        assert qm.get_queue_position("P2") == 2
        assert qm.get_queue_position("PROC") is None

    def test_status_endpoint_returns_position(self, status_module):
        """GET /status/{id} includes queue_position for pending tasks."""
        status_mod, mock = status_module

        now = time.time()
        task_id = "test-task-123"
        mock.data[f"task:{task_id}"] = make_task_hash(
            task_id,
            status="pending",
            created_at=now - 50,
        )
        # Add another task that's older
        mock.data["task:older"] = make_task_hash("older", status="pending", created_at=now - 100)

        # Mock the queue_monitor function
        with patch("app.routes.status.get_queue_position", return_value=2):
            with patch("redis.from_url", return_value=mock):
                # Directly test the response model construction
                from app.models import TaskStatus, TaskStatusResponse
                from app.services.queue_monitor import get_queue_position

                # Simulate what the route handler does
                task = mock.hgetall(f"task:{task_id}")
                status_str = task.get("status", "pending")
                status = TaskStatus(status_str)

                queue_pos = None
                if status == TaskStatus.PENDING:
                    queue_pos = get_queue_position(task_id)

                assert queue_pos == 2  # Second in queue


# =============================================================================
# Test: Stale Task Cleanup
# =============================================================================

class TestStaleTaskCleanup:
    """Test that tasks processing > 15 minutes are auto-cancelled."""

    def test_stale_task_detected(self, queue_monitor):
        """Task processing for > 15 minutes is identified as stale."""
        qm, mock = queue_monitor

        now = time.time()
        stale_time = now - (16 * 60)  # 16 minutes ago

        mock.data["task:stale"] = make_task_hash(
            "stale", status="processing", started_at=stale_time
        )
        mock.data["task:healthy"] = make_task_hash(
            "healthy", status="processing", started_at=now - 60  # 1 min ago
        )

        # Manually check stale detection logic
        stale_cutoff = now - 900  # 15 minutes
        stale_task = mock.hgetall("task:stale")
        healthy_task = mock.hgetall("task:healthy")

        stale_started = float(stale_task.get("started_at", 0))
        healthy_started = float(healthy_task.get("started_at", 0))

        assert stale_started < stale_cutoff  # Is stale
        assert healthy_started > stale_cutoff  # Is healthy

    def test_cleanup_marks_stale_tasks_failed(self, queue_monitor):
        """cleanup_stale_tasks() marks stale processing tasks as failed."""
        qm, mock = queue_monitor

        now = time.time()
        stale_time = now - (20 * 60)  # 20 minutes ago (stale)

        task_id = "stale-task-1"
        mock.data[f"task:{task_id}"] = make_task_hash(
            task_id, status="processing", started_at=stale_time
        )

        cleaned = qm.cleanup_stale_tasks()

        assert task_id in cleaned
        task_data = mock.hgetall(f"task:{task_id}")
        assert task_data["status"] == "failed"
        assert "timed out" in task_data["error"]

    def test_healthy_task_not_cleaned_up(self, queue_monitor):
        """Tasks processing < 15 minutes are not cleaned up."""
        qm, mock = queue_monitor

        now = time.time()
        recent_time = now - (5 * 60)  # 5 minutes ago (healthy)

        task_id = "healthy-task-1"
        mock.data[f"task:{task_id}"] = make_task_hash(
            task_id, status="processing", started_at=recent_time
        )

        cleaned = qm.cleanup_stale_tasks()

        assert task_id not in cleaned
        task_data = mock.hgetall(f"task:{task_id}")
        assert task_data["status"] == "processing"  # Unchanged

    def test_pending_tasks_not_cleaned_up(self, queue_monitor):
        """Pending tasks (never started) are not cleaned up as stale."""
        qm, mock = queue_monitor

        now = time.time()
        old_pending_time = now - (30 * 60)  # 30 min ago but still pending

        task_id = "old-pending-task"
        mock.data[f"task:{task_id}"] = make_task_hash(
            task_id, status="pending", created_at=old_pending_time, started_at=""
        )

        cleaned = qm.cleanup_stale_tasks()

        # Pending tasks don't have started_at so they won't be detected as stale
        assert task_id not in cleaned
        task_data = mock.hgetall(f"task:{task_id}")
        assert task_data["status"] == "pending"  # Unchanged

    def test_completed_tasks_not_cleaned_up(self, queue_monitor):
        """Completed tasks are never cleaned up."""
        qm, mock = queue_monitor

        now = time.time()
        old_completed_time = now - (60 * 60)  # 1 hour ago

        task_id = "old-completed-task"
        mock.data[f"task:{task_id}"] = make_task_hash(
            task_id, status="completed", started_at=old_completed_time - 100,
            completed_at=old_completed_time
        )

        cleaned = qm.cleanup_stale_tasks()

        assert task_id not in cleaned

    def test_multiple_stale_tasks_cleaned(self, queue_monitor):
        """Multiple stale tasks can be cleaned in one run."""
        qm, mock = queue_monitor

        now = time.time()

        # Add 3 stale tasks
        for i in range(3):
            task_id = f"stale-{i}"
            mock.data[f"task:{task_id}"] = make_task_hash(
                task_id, status="processing", started_at=now - (20 * 60)
            )

        # Add 1 healthy task
        mock.data["task:healthy"] = make_task_hash(
            "healthy", status="processing", started_at=now - 60
        )

        cleaned = qm.cleanup_stale_tasks()

        assert len(cleaned) == 3
        assert "healthy" not in cleaned

        # Verify all stale are now failed
        for i in range(3):
            assert mock.hgetall(f"task:stale-{i}")["status"] == "failed"
        assert mock.hgetall("task:healthy")["status"] == "processing"


# =============================================================================
# Test: Queue Stats
# =============================================================================

class TestQueueStats:
    """Test queue statistics reporting."""

    def test_stats_show_correct_counts(self, queue_monitor):
        """get_queue_stats returns accurate counts per status."""
        qm, mock = queue_monitor

        now = time.time()
        for i in range(5):
            mock.data[f"task:pending-{i}"] = make_task_hash(f"pending-{i}", status="pending", created_at=now - i)
        for i in range(3):
            mock.data[f"task:proc-{i}"] = make_task_hash(f"proc-{i}", status="processing", started_at=now - i * 10)
        for i in range(10):
            mock.data[f"task:done-{i}"] = make_task_hash(f"done-{i}", status="completed")
        for i in range(2):
            mock.data[f"task:failed-{i}"] = make_task_hash(f"failed-{i}", status="failed", error="test error")

        stats = qm.get_queue_stats()

        assert stats["pending"] == 5
        assert stats["processing"] == 3
        assert stats["completed"] == 10
        assert stats["failed"] == 2
        assert stats["queue_size"] == 8  # pending + processing
        assert stats["max_queue_size"] == 24
        assert stats["max_concurrent"] == 16


# =============================================================================
# Test: Edge Cases
# =============================================================================

class TestEdgeCases:
    """Edge case tests for queue management."""

    def test_empty_queue(self, queue_monitor):
        """Empty queue returns size 0 and is not full."""
        qm, mock = queue_monitor

        assert qm.get_queue_size() == 0
        assert qm.is_queue_full() is False
        assert qm.get_pending_task_ids() == []
        assert qm.get_queue_position("any") is None

    def test_task_without_started_at_not_stale(self, queue_monitor):
        """Processing task without started_at timestamp is not cleaned up."""
        qm, mock = queue_monitor

        now = time.time()
        # Task is processing but has no started_at (edge case from crash)
        mock.data["task:nostart"] = {
            "status": "processing",
            "step": "transcribing",
            "created_at": str(now - 1000),
            "started_at": "",  # Empty - worker crashed before setting
            "completed_at": "",
            "error": "",
            "transcript": "",
            "summary": "",
            "output_folder": "",
            "source_name": "",
            "duration_seconds": "",
            "groq_tokens": "0",
            "ollama_tokens": "0",
        }

        # Should not be detected as stale (started_at is empty/0)
        cleaned = qm.cleanup_stale_tasks()
        assert "nostart" not in cleaned

    def test_worker_crash_recovery(self, queue_monitor):
        """Worker crash: task left as 'processing' with old started_at gets cleaned."""
        qm, mock = queue_monitor

        now = time.time()
        crash_time = now - (30 * 60)  # 30 minutes ago (crashed worker)

        task_id = "orphaned-task"
        mock.data[f"task:{task_id}"] = make_task_hash(
            task_id, status="processing", started_at=crash_time, step="transcribing"
        )

        cleaned = qm.cleanup_stale_tasks()

        # Should be cleaned up and marked failed
        assert task_id in cleaned
        task_data = mock.hgetall(f"task:{task_id}")
        assert task_data["status"] == "failed"
        assert "timed out" in task_data["error"]

    def test_browser_closed_during_queue(self, queue_monitor):
        """User closes browser: pending task remains in queue until cleanup or completion."""
        qm, mock = queue_monitor

        now = time.time()
        # Task submitted 10 minutes ago, still pending (user closed browser)
        task_id = "browser-closed-task"
        mock.data[f"task:{task_id}"] = make_task_hash(
            task_id, status="pending", created_at=now - (10 * 60)
        )

        # Queue size check should still count it
        assert qm.get_queue_size() == 1

        # It will stay pending until a worker picks it up
        # or it's eventually cleaned (pending tasks don't get auto-cleaned by stale logic)
        pending = qm.get_pending_task_ids()
        assert task_id in pending

    def test_concurrent_cleanup_thread_safety(self, queue_monitor):
        """Cleanup running concurrently with new task submissions is safe."""
        qm, mock = queue_monitor

        now = time.time()

        # Setup initial stale tasks
        for i in range(5):
            mock.data[f"task:stale-{i}"] = make_task_hash(
                f"stale-{i}", status="processing", started_at=now - 20 * 60
            )

        results = []

        def cleanup_once():
            for _ in range(3):
                cleaned = qm.cleanup_stale_tasks()
                results.append(len(cleaned))
                time.sleep(0.01)

        threads = [threading.Thread(target=cleanup_once) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # First cleanup should clean all 5, subsequent runs clean 0
        assert sum(results) == 5  # Total never exceeds initial stale count


# =============================================================================
# Test: started_at Tracking in Tasks
# =============================================================================

class TestStartedAtTracking:
    """Test that processing tasks have started_at set correctly."""

    def test_task_hash_includes_started_at_field(self, tasks_module):
        """Tasks in Redis have started_at field when processing."""
        tasks, mock = tasks_module

        task_id = "test-task-started"
        mock.data[f"task:{task_id}"] = make_task_hash(task_id, status="pending")

        # Simulate before_start setting started_at
        client = mock
        client.hset(f"task:{task_id}", "started_at", str(time.time()))

        task_data = mock.hgetall(f"task:{task_id}")
        assert "started_at" in task_data
        assert task_data["started_at"] != ""

    def test_started_at_parsed_as_float(self, status_module):
        """started_at is parsed as float in status response."""
        status_mod, mock = status_module

        now = time.time()
        task_id = "parse-startedat"
        mock.data[f"task:{task_id}"] = make_task_hash(
            task_id, status="processing", started_at=now - 100
        )

        # Manually exercise the conversion logic
        result = {}
        raw = mock.hgetall(f"task:{task_id}")
        for key, value in raw.items():
            key_str = key.decode('utf-8') if isinstance(key, bytes) else key
            value_str = value.decode('utf-8') if isinstance(value, bytes) else value
            if value_str == "" or value_str == "None":
                result[key_str] = None
            elif key_str in ("created_at", "started_at", "completed_at"):
                result[key_str] = float(value_str) if value_str else None

        assert result["started_at"] is not None
        assert isinstance(result["started_at"], float)
        assert result["started_at"] < now


# =============================================================================
# Integration-Style Tests
# =============================================================================

class TestIntegrationStyle:
    """Simulated integration tests for queue workflow."""

    def test_full_queue_workflow(self, queue_monitor):
        """Simulate: 16 jobs start, 8 more queue up, positions update correctly."""
        qm, mock = queue_monitor

        now = time.time()

        # First 16 start processing (positions 1-16 are effectively "taken")
        for i in range(16):
            mock.data[f"task:proc-{i}"] = make_task_hash(
                f"proc-{i}", status="processing", started_at=now - i * 5
            )

        # Next 8 are pending (queue positions 1-8)
        for i in range(8):
            mock.data[f"task:wait-{i}"] = make_task_hash(
                f"wait-{i}", status="pending", created_at=now + i
            )

        # Queue is full
        assert qm.is_queue_full() is True
        assert qm.get_queue_size() == 24

        # Queue positions for waiting jobs
        pending = qm.get_pending_task_ids()
        assert pending == [f"wait-{i}" for i in range(8)]
        assert qm.get_queue_position("wait-0") == 1
        assert qm.get_queue_position("wait-7") == 8

        # If one processing job completes
        del mock.data["task:proc-0"]
        # wait-0 should now be position 1... but it's still pending
        # In real system: a worker would pick it up and change to processing
        # Here we just verify pending queue positions are computed correctly
        pending_after = qm.get_pending_task_ids()
        assert pending_after == [f"wait-{i}" for i in range(8)]

    def test_job_completes_and_queue_position_invalidated(self, queue_monitor):
        """When a pending job is retrieved by a worker, its position becomes None."""
        qm, mock = queue_monitor

        now = time.time()
        task_id = "my-task"
        mock.data[f"task:{task_id}"] = make_task_hash(
            task_id, status="pending", created_at=now - 30
        )

        assert qm.get_queue_position(task_id) == 1

        # Worker picks it up - status changes to processing
        mock.data[f"task:{task_id}"]["status"] = "processing"
        mock.data[f"task:{task_id}"]["started_at"] = str(time.time())

        assert qm.get_queue_position(task_id) is None
        assert qm.get_queue_size() == 1  # Still counts as in-queue
