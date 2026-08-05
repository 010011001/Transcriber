"""The browser must be able to tell us its direct-to-R2 upload died.

With R2 the bytes go browser -> Cloudflare, so the server never sees that leg
and cannot know it failed. /r2/init shipped with no failure counterpart, so the
browser told the USER "Transcription failed" and told us nothing — the task sat
at pending/uploading for the Redis key's ~7-day TTL while the person had
already been shown a failure (diagnosed on production 2026-08-05).
"""
import fakeredis
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(monkeypatch):
    r = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr("app.services.redis_service.get_redis_client", lambda: r)

    from app.main import app
    from app.middleware.auth import require_auth

    app.dependency_overrides[require_auth] = lambda: {"sub": "owner-1"}
    yield TestClient(app), r
    app.dependency_overrides.clear()


def _task(r, tid="t1", *, user="owner-1", status="pending", step="uploading"):
    r.hset(f"task:{tid}", mapping={
        "user_id": user, "status": status, "step": step, "source_name": "clip.mp4",
    })


def test_a_reported_failure_marks_the_task_failed(client):
    c, r = client
    _task(r)
    resp = c.post("/transcribe/file/r2/fail",
                  json={"task_id": "t1", "reason": "Upload failed with status 403"})
    assert resp.status_code == 200
    row = r.hgetall("task:t1")
    assert row["status"] == "failed"
    assert row["error"] == "Upload failed with status 403"


def test_the_REAL_reason_is_kept_not_flattened(client):
    """The whole point. 'Something went wrong' cost us the diagnosis last time."""
    c, r = client
    _task(r)
    c.post("/transcribe/file/r2/fail",
           json={"task_id": "t1", "reason": "Network error during upload"})
    assert r.hgetall("task:t1")["error"] == "Network error during upload"


def test_an_empty_reason_still_fails_the_task(client):
    c, r = client
    _task(r)
    c.post("/transcribe/file/r2/fail", json={"task_id": "t1", "reason": ""})
    row = r.hgetall("task:t1")
    assert row["status"] == "failed" and row["error"]


def test_it_leaves_the_inflight_set_honest(client):
    from app.services.redis_service import INFLIGHT_SET_KEY
    c, r = client
    _task(r)
    r.sadd(INFLIGHT_SET_KEY, "t1")
    c.post("/transcribe/file/r2/fail", json={"task_id": "t1", "reason": "x"})
    assert "t1" not in r.smembers(INFLIGHT_SET_KEY)


# ── it must not be a weapon ────────────────────────────────────────────────

def test_you_cannot_fail_someone_elses_upload(client):
    """A task id would otherwise be a bearer token for sabotage."""
    c, r = client
    _task(r, user="someone-else")
    resp = c.post("/transcribe/file/r2/fail", json={"task_id": "t1", "reason": "x"})
    assert resp.status_code == 403
    assert r.hgetall("task:t1")["status"] == "pending"


def test_an_unknown_task_is_404(client):
    c, _ = client
    assert c.post("/transcribe/file/r2/fail",
                  json={"task_id": "nope", "reason": "x"}).status_code == 404


def test_an_overlong_reason_is_rejected(client):
    """It is attacker-controllable and gets stored."""
    c, r = client
    _task(r)
    resp = c.post("/transcribe/file/r2/fail",
                  json={"task_id": "t1", "reason": "x" * 5000})
    assert resp.status_code == 422


# ── it must not overwrite real progress ────────────────────────────────────

def test_a_task_a_worker_owns_is_not_clobbered(client):
    """A late report from a browser must not undo work already in flight."""
    c, r = client
    _task(r, status="processing", step="transcribing")
    resp = c.post("/transcribe/file/r2/fail", json={"task_id": "t1", "reason": "x"})
    assert resp.status_code == 200 and resp.json().get("noop") is True
    assert r.hgetall("task:t1")["status"] == "processing"


def test_a_completed_task_is_not_clobbered(client):
    c, r = client
    _task(r, status="completed", step="")
    c.post("/transcribe/file/r2/fail", json={"task_id": "t1", "reason": "x"})
    assert r.hgetall("task:t1")["status"] == "completed"


def test_reporting_twice_is_harmless(client):
    c, r = client
    _task(r)
    c.post("/transcribe/file/r2/fail", json={"task_id": "t1", "reason": "first"})
    second = c.post("/transcribe/file/r2/fail", json={"task_id": "t1", "reason": "second"})
    assert second.status_code == 200
    assert r.hgetall("task:t1")["error"] == "first", "a repeat report overwrote the real cause"


# ── the user-facing wording ────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expect", [
    ("Network error during upload", "connection dropped"),
    ("Upload failed with status 403: Forbidden", "rejected by our file storage"),
    ("Upload aborted", "stopped before it finished"),
])
def test_upload_errors_get_a_specific_message(raw, expect):
    """These used to fall through to 'Something went wrong', which is why the
    real 2026-08-05 failure could not be diagnosed afterwards."""
    import re
    from pathlib import Path
    src = Path("frontend/src/utils/errorMessages.ts").read_text(encoding="utf-8")
    # Find the pattern line whose regex matches this raw error.
    for line in src.splitlines():
        m = re.search(r"pattern:\s*/([^/]+)/i", line)
        if m and re.search(m.group(1), raw, re.IGNORECASE):
            assert expect in line, f"{raw!r} matched {m.group(1)!r} but not the expected copy"
            return
    pytest.fail(f"no pattern matches {raw!r} — it would fall through to the generic message")
