"""Severity-routed Telegram alerts for sentry incidents."""
import logging
import httpx
from app.config import settings
from app.services.telegram_service import _api
from hermes.sentry.checks import Incident

logger = logging.getLogger(__name__)
_EMOJI = {"low": "🟢", "medium": "🟡", "high": "🟠", "critical": "🔴"}


def _send(text: str) -> None:
    try:
        httpx.post(_api("sendMessage"),
                   json={"chat_id": settings.TELEGRAM_ADMIN_CHAT_ID, "text": text}, timeout=15)
    except Exception as e:
        logger.warning(f"sentry telegram send failed: {e}")


def send_incident(inc: Incident, explanation: str, recall: list) -> None:
    lines = [f"{_EMOJI.get(inc.severity, '🟡')} SENTRY · {inc.severity} · {inc.category}",
             inc.title, inc.detail, "", f"🔎 SoundinkedAI: {explanation}"]
    if recall:
        lines.append(f"🧠 Seen {len(recall)}× before "
                     f"(most recent: \"{(recall[0].get('detail') or '')[:80]}\").")
    _send("\n".join(lines))


def send_resolution(check_key: str, title: str = "") -> None:
    _send(f"✅ Resolved · {title or check_key}")


def send_worker_errors(records: list) -> None:
    """One batched alert for new uncaught task failures (the error firehose),
    grouped by (task, exception type) so a burst is a few lines, not a flood."""
    if not records:
        return
    from collections import Counter
    groups = Counter((r.get("task"), r.get("exc_type")) for r in records)
    lines = [f"🔴 SENTRY · errors · {len(records)} new task failure(s)"]
    for (task, exc), n in groups.most_common(10):
        sample = next((r.get("exc") for r in records
                       if r.get("task") == task and r.get("exc_type") == exc), "")
        lines.append(f" • {exc} ×{n} — {task}: {(sample or '')[:120]}")
    _send("\n".join(lines))


def send_digest(rows: list) -> None:
    if not rows:
        return
    lines = [f"🗒️ Sentry digest — {len(rows)} low/medium incident(s):"]
    for row in rows[:20]:
        lines.append(f" {_EMOJI.get(row.get('severity'), '🟡')} {row.get('title')} — "
                     f"{(row.get('detail') or '')[:80]}")
    _send("\n".join(lines))
