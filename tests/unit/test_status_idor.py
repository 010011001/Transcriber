"""IDOR guard on GET /status/{task_id} and GET /api/v1/status/{task_id}.

A task may only be read by its owner or by an in-flight-dedup watcher
(granted via status_auth.grant_watcher when a second user submits the same
URL while it is still processing). Anyone else gets a 404 identical to a
missing task, so the endpoint is not an existence oracle. Watchers get the
transcript but never the owner's updated_balance / output_folder / raw error.
"""
import json
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.middleware.auth import require_auth, require_api_key
from app.routes import status as status_route
from app.routes import api_v1
from app.services.status_auth import grant_watcher

OWNER = "user-a"
STRANGER = "user-b"
WATCHER = "user-c"
TASK = "11111111-2222-3333-4444-555555555555"


def _seed_task(fake_redis, task_id=TASK, user_id=OWNER, status="completed"):
    fake_redis.hset(f"task:{task_id}", mapping={
        "status": status,
        "user_id": user_id,
        "transcript": "hello world transcript",
        "source_name": "My Video",
        "output_folder": "/outputs/abc",
        "error": "raw internal error detail" if status == "failed" else "",
        "duration_seconds": "60",
        "groq_tokens": "10",
        "ollama_tokens": "0",
        "updated_balance": json.dumps({"free_credits": 1.0, "basic_credits": 0,
                                       "pro_credits": 0, "total_credits": 1.0}),
    })


def _client(as_user):
    app = FastAPI()
    app.include_router(status_route.router)
    app.dependency_overrides[require_auth] = lambda: {"sub": as_user, "email": "t@x.com"}
    return TestClient(app)


def _v1_client(as_user):
    app = FastAPI()
    app.include_router(api_v1.router)
    app.dependency_overrides[require_api_key] = lambda: {"sub": as_user, "email": "t@x.com"}
    return TestClient(app)


# ── Web endpoint /status/{task_id} ──────────────────────────────────────────

def test_owner_gets_full_payload(fake_redis):
    _seed_task(fake_redis)
    resp = _client(OWNER).get(f"/status/{TASK}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["transcript"] == "hello world transcript"
    assert body["updated_balance"]["total_credits"] == 1.0
    assert body["output_folder"] == "/outputs/abc"


def test_non_owner_gets_404(fake_redis):
    _seed_task(fake_redis)
    resp = _client(STRANGER).get(f"/status/{TASK}")
    assert resp.status_code == 404
    assert "transcript" not in resp.json()


def test_non_owner_404_on_supabase_fallback(fake_redis):
    # Redis miss → Supabase fallback row owned by A → stranger still 404s.
    fallback = {"user_id": OWNER, "status": "completed",
                "transcript": "secret", "coach_qa": []}
    with patch.object(status_route, "_get_task_from_supabase", return_value=fallback):
        resp = _client(STRANGER).get(f"/status/{TASK}")
    assert resp.status_code == 404


def test_watcher_gets_transcript_but_redacted_fields(fake_redis):
    _seed_task(fake_redis)
    grant_watcher(TASK, WATCHER)
    resp = _client(WATCHER).get(f"/status/{TASK}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["transcript"] == "hello world transcript"
    assert body["updated_balance"] is None
    assert body["output_folder"] is None
    assert body["error"] is None


def test_unknown_task_404(fake_redis):
    with patch.object(status_route, "_get_task_from_supabase", return_value=None):
        resp = _client(OWNER).get("/status/no-such-task")
    assert resp.status_code == 404


# ── Public API endpoint /api/v1/status/{task_id} ───────────────────────────

def test_v1_owner_gets_transcript(fake_redis):
    _seed_task(fake_redis)
    resp = _v1_client(OWNER).get(f"/api/v1/status/{TASK}")
    assert resp.status_code == 200
    assert resp.json()["transcript"] == "hello world transcript"


def test_v1_non_owner_gets_404(fake_redis):
    _seed_task(fake_redis)
    resp = _v1_client(STRANGER).get(f"/api/v1/status/{TASK}")
    assert resp.status_code == 404


def test_v1_watcher_allowed_and_error_redacted(fake_redis):
    _seed_task(fake_redis, status="failed")
    grant_watcher(TASK, WATCHER)
    resp = _v1_client(WATCHER).get(f"/api/v1/status/{TASK}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "failed"
    assert body["error"] == "Transcription failed"
    assert "raw internal" not in body["error"]
