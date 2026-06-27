"""The public v1 URL endpoint must NOT leak the global URL cache.

A cached URL and a brand-new URL must look IDENTICAL to the API caller: both
return status="processing" + a task_id and force the caller to poll
/status/{task_id}. The old behavior returned status="completed" + the full
transcript + task_id=null on a cache hit, which let a developer infer that a
global cross-user cache exists. These tests guard against that regression.
"""
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes import api_v1
from app.middleware.auth import require_api_key


def build_client(store):
    app = FastAPI()
    app.include_router(api_v1.router)
    app.dependency_overrides[require_api_key] = lambda: {"sub": "u1", "email": "u@x.com"}

    patches = [
        # Feature flag on.
        patch.object(api_v1.settings, "URL_TRANSCRIPTION_ENABLED", True),
        # Skip the network metadata fetch (yt_dlp) — it's optional, only feeds
        # estimated_seconds; raising makes the handler fall through cleanly.
        patch("yt_dlp.YoutubeDL", side_effect=Exception("no network in test")),
        # These are imported INSIDE the handler, so patch them at their source.
        patch(
            "app.services.user_service.get_user_profile",
            return_value={"subscription_tier": "pro"},
        ),
        patch("app.services.transcription_service.check_concurrent_limit", return_value=None),
    ]
    for p in patches:
        p.start()
        store.append(p)
    return TestClient(app)


def _post_url(client):
    return client.post(
        "/api/v1/transcribe/url",
        json={"url": "https://youtube.com/watch?v=dQw4w9WgXcQ"},
    )


def test_cache_hit_returns_processing_not_completed():
    """A cached URL must come back as processing + task_id, never completed."""
    store = []
    client = build_client(store)
    # The service replays a cache hit as a normal background task and returns
    # the SAME shape as a miss (processing + task_id). The endpoint must just
    # pass that through — no separate "completed from cache" path.
    with patch.object(
        api_v1, "service_transcribe_url",
        return_value={"task_id": "task-cached", "status": "processing"},
    ):
        resp = _post_url(client)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "processing"
    assert body["task_id"] == "task-cached"
    # The leak signals must be absent: no synchronous transcript, no null task_id.
    assert body["task_id"] is not None
    assert body.get("transcript") is None
    for p in store:
        p.stop()


def test_cache_miss_returns_same_shape_as_hit():
    """A brand-new URL returns the identical processing + task_id shape."""
    store = []
    client = build_client(store)
    with patch.object(
        api_v1, "service_transcribe_url",
        return_value={"task_id": "task-fresh", "status": "processing"},
    ):
        resp = _post_url(client)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "processing"
    assert body["task_id"] == "task-fresh"
    assert body.get("transcript") is None
    for p in store:
        p.stop()


def test_endpoint_always_delegates_to_service():
    """The handler must call the transcription service (which owns the cache),
    not short-circuit on its own cache lookup."""
    store = []
    client = build_client(store)
    with patch.object(
        api_v1, "service_transcribe_url",
        return_value={"task_id": "t1", "status": "processing"},
    ) as svc:
        _post_url(client)
    svc.assert_called_once()
    assert svc.call_args.kwargs.get("via_api") is True
    for p in store:
        p.stop()
