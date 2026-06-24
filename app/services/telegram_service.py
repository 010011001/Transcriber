"""Outbound Telegram Bot API helpers for Hermes bug reports."""
import logging
import httpx
from app.config import settings

logger = logging.getLogger(__name__)

_SEV_EMOJI = {"low": "🟢", "medium": "🟡", "high": "🟠", "critical": "🔴"}


def _api(method: str) -> str:
    return f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/{method}"


def format_report_text(report: dict, findings: dict) -> str:
    sev = (findings.get("severity") or "medium").lower()
    return (
        f"{_SEV_EMOJI.get(sev, '🟡')} Bug report · {sev}\n"
        f"From: {report.get('user_email', '?')}   Page: {report.get('page_url', '?')}\n"
        f"Category: {report.get('category', '?')}\n\n"
        f"Doing: {report.get('what_doing', '')}\n"
        f"Wrong: {report.get('what_wrong', '')}\n"
        f"Expected: {report.get('what_expected', '') or '—'}\n\n"
        f"🔎 SoundinkedAI\n"
        f"Root cause: {findings.get('root_cause', '')}\n"
        f"Suggestion: {findings.get('suggestion', '')}\n"
        f"{findings.get('summary', '')}"
    )


def _report_keyboard(report_id: str) -> dict:
    return {"inline_keyboard": [[
        {"text": "✅ Mark resolved", "callback_data": f"resolve:{report_id}"},
        {"text": "✍️ Reply to user", "callback_data": f"reply:{report_id}"},
    ]]}


def send_report(report: dict, findings: dict, screenshot_bytes: bytes | None = None) -> int | None:
    chat_id = settings.TELEGRAM_ADMIN_CHAT_ID
    text = format_report_text(report, findings)
    keyboard = _report_keyboard(report["id"])
    try:
        if screenshot_bytes:
            resp = httpx.post(
                _api("sendPhoto"),
                data={"chat_id": chat_id, "caption": text[:1024]},
                files={"photo": ("screenshot.png", screenshot_bytes, "image/png")},
                timeout=15,
            )
            # Buttons can't ride on a multipart sendPhoto cleanly; send them as a follow-up.
            httpx.post(_api("sendMessage"), json={
                "chat_id": chat_id, "text": "Actions:", "reply_markup": keyboard}, timeout=15)
        else:
            resp = httpx.post(_api("sendMessage"), json={
                "chat_id": chat_id, "text": text, "reply_markup": keyboard}, timeout=15)
        resp.raise_for_status()
        return resp.json().get("result", {}).get("message_id")
    except Exception as e:
        logger.warning(f"Telegram send_report failed for {report.get('id')}: {e}")
        return None


def answer_callback(callback_id: str) -> None:
    try:
        httpx.post(_api("answerCallbackQuery"), json={"callback_query_id": callback_id}, timeout=10)
    except Exception as e:
        logger.warning(f"answerCallbackQuery failed: {e}")


def edit_message_resolved(message_id: int) -> None:
    try:
        httpx.post(_api("editMessageReplyMarkup"), json={
            "chat_id": settings.TELEGRAM_ADMIN_CHAT_ID, "message_id": message_id,
            "reply_markup": {"inline_keyboard": [[{"text": "✅ Resolved", "callback_data": "noop"}]]},
        }, timeout=10)
    except Exception as e:
        logger.warning(f"editMessageReplyMarkup failed: {e}")


def send_force_reply(prompt: str) -> int | None:
    try:
        resp = httpx.post(_api("sendMessage"), json={
            "chat_id": settings.TELEGRAM_ADMIN_CHAT_ID, "text": prompt,
            "reply_markup": {"force_reply": True},
        }, timeout=10)
        return resp.json().get("result", {}).get("message_id")
    except Exception as e:
        logger.warning(f"send_force_reply failed: {e}")
        return None
