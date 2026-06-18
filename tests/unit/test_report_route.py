import json
from unittest.mock import MagicMock, patch
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes import report as report_route
from app.middleware.auth import require_auth


def build_client(store, allowed=True):
    app = FastAPI()
    app.include_router(report_route.router)
    app.dependency_overrides[require_auth] = lambda: {"sub": "u1", "email": "u@x.com"}

    fake_supabase = MagicMock()
    insert_chain = fake_supabase.table.return_value.insert.return_value
    insert_chain.execute.return_value = MagicMock(data=[{"id": "r1"}])

    save_mock = MagicMock(return_value="r1.png")
    patches = [
        patch.object(report_route, "get_supabase_client", return_value=fake_supabase),
        patch.object(report_route, "check_rate_limit", return_value=allowed),
        patch.object(report_route, "enqueue_analysis"),
        patch.object(report_route, "save_screenshot", save_mock),
    ]
    for p in patches:
        p.start()
        store.append(p)
    return TestClient(app), save_mock


def test_submit_creates_report_and_enqueues():
    store = []
    client, _ = build_client(store)
    resp = client.post("/report/bug", data={
        "category": "transcription", "what_doing": "uploading",
        "what_wrong": "stuck", "page_url": "/processing",
        "client_errors": json.dumps(["boom"]),
    })
    assert resp.status_code == 202
    assert resp.json()["report_id"] == "r1"
    for p in store:
        p.stop()


def test_submit_with_screenshot_saves_locally():
    store = []
    client, save_mock = build_client(store)
    resp = client.post(
        "/report/bug",
        data={"category": "ui", "what_doing": "x", "what_wrong": "y"},
        files={"screenshot": ("shot.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
    )
    assert resp.status_code == 202
    save_mock.assert_called_once()
    args = save_mock.call_args[0]
    assert args[0] == "r1.png" and args[1] == b"\x89PNG\r\n\x1a\nfake"
    for p in store:
        p.stop()


def test_rate_limited_returns_429():
    store = []
    client, _ = build_client(store, allowed=False)
    resp = client.post("/report/bug", data={
        "category": "ui", "what_doing": "x", "what_wrong": "y"})
    assert resp.status_code == 429
    for p in store:
        p.stop()


def test_missing_required_field_is_422():
    store = []
    client, _ = build_client(store)
    resp = client.post("/report/bug", data={"category": "ui", "what_doing": "x"})
    assert resp.status_code == 422
    for p in store:
        p.stop()
