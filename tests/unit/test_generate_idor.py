"""IDOR guard on the /generate/* family.

Every /generate/* endpoint returns (or acts on) transcript-derived data —
analysis, AI cards, translations, generated content — keyed on task_id with no
user_id filter in the underlying reads (_get_task_transcript,
get_task_transcript, and the raw .eq("task_id", ...) selects). Before this fix,
any authenticated stranger who leaked or guessed a task_id got 200 + full
content. This mirrors the /status/{task_id} fix: owner/watcher only, everyone
else gets a 404 identical to a missing task (no existence oracle).

These tests assert the guard, not the downstream AI pipeline: the service layer
is patched so the endpoint's own ownership decision is what's under test. A
stranger must get 404 on EVERY endpoint; an owner must get PAST the guard (the
guard never 404s the owner).
"""
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.middleware.auth import require_auth
from app.routes import generate as gen
from app.services.status_auth import grant_watcher

OWNER = "owner-user"
STRANGER = "stranger-user"
WATCHER = "watcher-user"
TASK = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def _seed_task(fake_redis, user_id=OWNER, status="completed"):
    fake_redis.hset(f"task:{TASK}", mapping={
        "status": status,
        "user_id": user_id,
        "transcript": "the owner's private transcript",
        "source_name": "Owner Video",
    })


def _client(as_user):
    """App with only the generate router; auth + paid-tier gate overridden so
    every request authenticates as `as_user` and passes the tier check. What
    remains under test is _authorize_generate_read's ownership decision."""
    app = FastAPI()
    app.include_router(gen.router)
    app.dependency_overrides[require_auth] = lambda: {"sub": as_user, "email": "t@x.com"}
    # require_paid_tier is a distinct dependency object; override it too so the
    # paid-tier check never masks the IDOR guard under test.
    app.dependency_overrides[gen.require_paid_tier] = lambda: {"sub": as_user, "email": "t@x.com"}
    return TestClient(app, raise_server_exceptions=False)


# Each entry: (method, path). The path is what a stranger would hit with a
# leaked task_id. Every read/act-on-transcript endpoint in generate.py.
ENDPOINTS = [
    ("post", f"/generate/analyze/{TASK}"),
    ("get", f"/generate/analyze/{TASK}"),
    ("get", f"/generate/detect-type/{TASK}"),
    ("get", f"/generate/card/{TASK}/blog_summary"),
    ("get", f"/generate/card-versions/{TASK}/blog_summary"),
    ("post", f"/generate/card-preference/{TASK}/blog_summary"),
    ("post", f"/generate/card/{TASK}/blog_summary/new"),
    ("post", f"/generate/custom/{TASK}"),
    ("get", f"/generate/detect-language/{TASK}"),
    ("post", f"/generate/translate/{TASK}"),
    ("get", f"/generate/translate-status/{TASK}"),
    ("get", f"/generate/restore-state/{TASK}"),
    ("post", f"/generate/{TASK}/action"),
    ("get", f"/generate/{TASK}/summary"),
    ("post", f"/generate/{TASK}"),
]


def _call(client, method, path):
    body = {}
    if path.endswith("/action"):
        body = {"action_id": "summarise"}
    elif path.endswith(f"/generate/{TASK}"):
        body = {"action_type": "summary"}
    elif "card-preference" in path:
        body = {"version": 1}
    elif "/custom/" in path:
        body = {"prompt": "do a thing"}
    fn = getattr(client, method)
    return fn(path, json=body) if method == "post" else fn(path)


# ── The core guard property: stranger gets 404 on every endpoint ─────────────

@pytest.mark.parametrize("method,path", ENDPOINTS)
def test_stranger_gets_404_on_every_endpoint(fake_redis, method, path):
    _seed_task(fake_redis)
    resp = _call(_client(STRANGER), method, path)
    assert resp.status_code == 404, (
        f"{method.upper()} {path} leaked to stranger: {resp.status_code} {resp.text[:200]}"
    )
    # And never any transcript-derived content in the body.
    assert "private transcript" not in resp.text


@pytest.mark.parametrize("method,path", ENDPOINTS)
def test_owner_passes_the_guard(fake_redis, method, path):
    """Owner must never be 404'd BY THE GUARD. We patch every downstream
    service so the handler returns cleanly; the assertion is simply that the
    owner is not rejected with the guard's 404 'Task not found'."""
    _seed_task(fake_redis)
    with _patch_downstream():
        resp = _call(_client(OWNER), method, path)
    # The guard raises 404 detail="Task not found". Any other outcome means the
    # owner got past the guard (200, 402, 500 from a stub, etc. are all fine).
    if resp.status_code == 404:
        assert resp.json().get("detail") != "Task not found", (
            f"{method.upper()} {path} wrongly 404'd the OWNER at the guard"
        )


@pytest.mark.parametrize("method,path", ENDPOINTS)
def test_watcher_passes_the_guard(fake_redis, method, path):
    """An in-flight dedup watcher is authorized to read, same as /status."""
    _seed_task(fake_redis)
    grant_watcher(TASK, WATCHER)
    with _patch_downstream():
        resp = _call(_client(WATCHER), method, path)
    if resp.status_code == 404:
        assert resp.json().get("detail") != "Task not found", (
            f"{method.upper()} {path} wrongly 404'd a WATCHER at the guard"
        )


# ── Regression: the 4 endpoints the pentest actually probed ─────────────────

def test_regression_probed_four_stranger_blocked(fake_redis):
    _seed_task(fake_redis)
    c = _client(STRANGER)
    for method, path in [
        ("get", f"/generate/detect-type/{TASK}"),
        ("post", f"/generate/analyze/{TASK}"),
        ("get", f"/generate/card/{TASK}/blog_summary"),
        ("get", f"/generate/card-versions/{TASK}/blog_summary"),
    ]:
        resp = _call(c, method, path)
        assert resp.status_code == 404, f"{path} still leaks"


def test_unknown_task_404_for_everyone(fake_redis):
    # No seed → task absent in Redis and Supabase → 404 even for the "owner".
    with patch.object(gen, "_get_task_from_supabase", return_value=None):
        resp = _client(OWNER).get(f"/generate/detect-type/{TASK}")
    assert resp.status_code == 404


def test_supabase_fallback_owner_check(fake_redis):
    # Redis miss, Supabase row owned by OWNER → stranger still 404s.
    fallback = {"user_id": OWNER, "status": "completed", "transcript": "x"}
    with patch.object(gen, "_get_task_from_supabase", return_value=fallback):
        resp = _client(STRANGER).get(f"/generate/detect-type/{TASK}")
    assert resp.status_code == 404


def _patch_downstream():
    """Neutralize every service the handlers call so owner/watcher requests
    resolve without touching Supabase/Ollama. Returns a context manager."""
    import contextlib

    ctx = contextlib.ExitStack()
    stubs = {
        "service_analyze_transcript": {"content_type": "generic", "confidence": 0.9,
                                       "detected_context": "", "suggested_actions": []},
        "service_get_analysis": {"content_type": "generic", "confidence": 0.9,
                                 "detected_context": "", "suggested_actions": []},
        "_get_task_transcript": "some transcript text",
    }
    ctx.enter_context(patch.object(gen, "service_analyze_transcript", return_value=stubs["service_analyze_transcript"]))
    ctx.enter_context(patch.object(gen, "service_get_analysis", return_value=stubs["service_get_analysis"]))
    ctx.enter_context(patch.object(gen, "_get_task_transcript", return_value=stubs["_get_task_transcript"]))
    ctx.enter_context(patch.object(gen, "_resolve_content_type", side_effect=Exception("skip ollama")))
    ctx.enter_context(patch.object(gen, "get_card_versions", return_value=[]))
    ctx.enter_context(patch.object(gen, "get_user_card_preference", return_value=0))
    ctx.enter_context(patch.object(gen, "save_user_card_preference", return_value=True))
    ctx.enter_context(patch.object(gen, "generate_card", return_value={"versions": [], "new_version_generated": False}))
    ctx.enter_context(patch.object(gen, "generate_card_new_version", return_value={"version": 1, "content": "x"}))
    ctx.enter_context(patch.object(gen, "generate_custom", return_value="custom out"))
    ctx.enter_context(patch.object(gen, "consume_ai_card", return_value=None))
    ctx.enter_context(patch.object(gen, "check_ai_card_limit", return_value=None))
    ctx.enter_context(patch.object(gen, "get_all_card_states", return_value={}))
    ctx.enter_context(patch.object(gen, "service_generate_action_content", return_value={"content": "x"}))
    ctx.enter_context(patch.object(gen, "service_get_generated_content", return_value={"content": "x", "task_id": TASK, "action_type": "summary"}))
    ctx.enter_context(patch.object(gen, "service_generate_content", return_value={"content": "x", "task_id": TASK, "action_type": "summary"}))
    ctx.enter_context(patch.object(gen, "get_supabase_client", side_effect=Exception("skip supabase")))
    return ctx
