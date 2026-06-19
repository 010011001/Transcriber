from unittest.mock import MagicMock, patch
import fakeredis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.routes import telegram as tg


def build_client(store):
    app = FastAPI()
    app.include_router(tg.router)
    fake_redis = fakeredis.FakeStrictRedis(decode_responses=True)
    fake_supabase = MagicMock()
    sel = fake_supabase.table.return_value.select.return_value.eq.return_value
    sel.execute.return_value = MagicMock(data=[{"id": "11111111-1111-1111-1111-111111111111", "user_id": "u1",
                                                "user_email": "u@x.com",
                                                "telegram_message_id": 10,
                                                "hermes_episode_id": "ep1"}])
    for p in [
        patch.object(tg, "get_redis_client", return_value=fake_redis),
        patch.object(tg, "get_supabase_client", return_value=fake_supabase),
        patch.object(tg, "settings"),
    ]:
        p.start()
        store.append(p)
    tg.settings.TELEGRAM_WEBHOOK_SECRET = "secret"
    tg.settings.TELEGRAM_ADMIN_CHAT_ID = "999"
    return TestClient(app), fake_supabase


def test_rejects_bad_secret():
    store = []
    client, fake_supabase = build_client(store)
    resp = client.post("/telegram/webhook",
                       headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
                       json={"callback_query": {"id": "c", "data": "resolve:r1",
                                                "message": {"chat": {"id": 999}}}})
    assert resp.status_code == 200  # always 200, but no action
    fake_supabase.table.return_value.update.assert_not_called()
    for p in store:
        p.stop()


def test_resolve_callback_marks_resolved():
    store = []
    client, fake_supabase = build_client(store)
    with patch.object(tg, "answer_callback"), \
         patch.object(tg, "edit_message_resolved"), \
         patch.object(tg, "record_feedback") as fb:
        resp = client.post("/telegram/webhook",
                           headers={"X-Telegram-Bot-Api-Secret-Token": "secret"},
                           json={"callback_query": {"id": "c", "data": "resolve:11111111-1111-1111-1111-111111111111",
                                                    "from": {"id": 999},
                                                    "message": {"chat": {"id": 999}}}})
    assert resp.status_code == 200
    updates = [c.args[0] for c in fake_supabase.table.return_value.update.call_args_list if c.args]
    assert any(u.get("status") == "resolved" for u in updates)
    fb.assert_called_once()
    for p in store:
        p.stop()
