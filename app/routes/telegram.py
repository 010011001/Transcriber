"""Inbound Telegram webhook for Hermes bug-report buttons. Public endpoint —
secured by secret-token header AND admin chat-id match. Always returns 200."""
import logging
import secrets
from uuid import UUID
from fastapi import APIRouter, Request, Header
from typing import Optional

from app.config import settings
from app.services.redis_service import get_redis_client
from app.services.supabase_client import get_supabase_client
from app.services.telegram_service import (
    answer_callback, edit_message_resolved, send_force_reply,
)
from app.services.notification_service import create_notification
from app.services.email_service import send_bug_reply_email
from hermes import record_feedback

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/telegram", tags=["telegram"])
_REPLY_TTL = 600  # seconds the bot waits for the operator's reply text


def _is_admin(chat_id) -> bool:
    return str(chat_id) == str(settings.TELEGRAM_ADMIN_CHAT_ID)


@router.post("/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: Optional[str] = Header(default=None),
):
    # Fail closed if the secret isn't configured, and compare in constant time.
    expected = settings.TELEGRAM_WEBHOOK_SECRET
    if not expected or not secrets.compare_digest(x_telegram_bot_api_secret_token or "", expected):
        return {"ok": True}
    try:
        update = await request.json()
    except Exception:
        return {"ok": True}

    cb = update.get("callback_query")
    msg = update.get("message")

    if cb and _is_admin(cb.get("message", {}).get("chat", {}).get("id")):
        _handle_callback(cb)
    elif msg and _is_admin(msg.get("chat", {}).get("id")) and msg.get("reply_to_message"):
        await _handle_reply_text(msg)
    return {"ok": True}


def _handle_callback(cb: dict) -> None:
    data = cb.get("data", "")
    answer_callback(cb.get("id"))
    if data.startswith("resolve:"):
        report_id = data.split(":", 1)[1]
        try:
            UUID(report_id)  # reject malformed ids before querying
        except ValueError:
            return
        client = get_supabase_client()
        res = client.table("bug_reports").select("*").eq("id", report_id).execute()
        report = (res.data or [None])[0]
        if not report:
            return
        from datetime import datetime, timezone
        client.table("bug_reports").update(
            {"status": "resolved", "resolved_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", report_id).execute()
        if report.get("telegram_message_id"):
            edit_message_resolved(report["telegram_message_id"])
        record_feedback(report.get("hermes_episode_id"), {"resolved": True})
    elif data.startswith("reply:"):
        report_id = data.split(":", 1)[1]
        try:
            UUID(report_id)
        except ValueError:
            return
        prompt_mid = send_force_reply(f"Reply to user for report {report_id}:")
        if prompt_mid:
            get_redis_client().setex(f"tg:reply:{prompt_mid}", _REPLY_TTL, report_id)


async def _handle_reply_text(msg: dict) -> None:
    prompt_mid = msg.get("reply_to_message", {}).get("message_id")
    report_id = get_redis_client().get(f"tg:reply:{prompt_mid}")
    if not report_id:
        return
    if isinstance(report_id, bytes):
        report_id = report_id.decode()
    reply_text = msg.get("text", "")
    client = get_supabase_client()
    res = client.table("bug_reports").select("*").eq("id", report_id).execute()
    report = (res.data or [None])[0]
    if not report:
        return
    # Fan out: in-app notification + email.
    create_notification(
        user_id=report["user_id"], type="bug_reply",
        title="Update on your report", message=reply_text, link=None,
    )
    if report.get("user_email"):
        try:
            await send_bug_reply_email(report["user_email"], reply_text)
        except Exception as e:
            logger.warning(f"reply email failed: {e}")
    record_feedback(report.get("hermes_episode_id"), {"replied": True})
    get_redis_client().delete(f"tg:reply:{prompt_mid}")
