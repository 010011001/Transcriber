"""Incident persistence (hermes_incidents) + Redis dedup state + recall."""
import json
import logging
import time
from app.services.supabase_client import get_supabase_client
from app.services.redis_service import get_redis_client
from hermes.sentry.checks import Incident
from hermes.sentry.settings import scfg

logger = logging.getLogger(__name__)
_SEV_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}
_ACTIVE_PREFIX = "sentry:active:"


def record(inc: Incident) -> str:
    try:
        res = get_supabase_client().table("hermes_incidents").insert({
            "check_key": inc.check_key, "category": inc.category, "severity": inc.severity,
            "title": inc.title, "detail": inc.detail, "metric": inc.metric, "status": "open",
        }).execute()
        return (res.data or [{}])[0].get("id", "")
    except Exception as e:
        logger.warning(f"incident record failed for {inc.check_key}: {e}")
        return ""


def recall(inc: Incident) -> list:
    try:
        n = scfg()["recall_count"]
        res = (get_supabase_client().table("hermes_incidents")
               .select("detail, resolved_at, created_at, llm_explanation")
               .eq("check_key", inc.check_key).eq("status", "resolved")
               .order("created_at", desc=True).limit(n).execute())
        return res.data or []
    except Exception as e:
        logger.warning(f"recall failed for {inc.check_key}: {e}")
        return []


def _active(check_key: str):
    raw = get_redis_client().get(f"{_ACTIVE_PREFIX}{check_key}")
    return json.loads(raw) if raw else None


def should_alert(check_key: str, severity: str) -> bool:
    st = _active(check_key)
    if not st:
        return True  # brand-new incident
    if _SEV_RANK[severity] > _SEV_RANK.get(st.get("severity", "low"), 1):
        return True  # escalated
    cooldown = scfg()["cooldown_sec"]
    return (time.time() - st.get("last_alert", 0)) >= cooldown


def open_incident(check_key: str, severity: str) -> None:
    get_redis_client().set(f"{_ACTIVE_PREFIX}{check_key}",
                           json.dumps({"severity": severity, "last_alert": time.time()}))


def active_keys() -> list:
    client = get_redis_client()
    return [k.split(_ACTIVE_PREFIX, 1)[-1] for k in client.scan_iter(match=f"{_ACTIVE_PREFIX}*")]


def resolve(check_key: str) -> None:
    get_redis_client().delete(f"{_ACTIVE_PREFIX}{check_key}")
    try:
        from datetime import datetime, timezone
        (get_supabase_client().table("hermes_incidents")
         .update({"status": "resolved", "resolved_at": datetime.now(timezone.utc).isoformat()})
         .eq("check_key", check_key).eq("status", "open").execute())
    except Exception as e:
        logger.warning(f"resolve DB update failed for {check_key}: {e}")


def mark_for_digest(inc_id: str) -> None:
    if inc_id:
        get_redis_client().sadd("sentry:digest_pending", inc_id)


def pending_digest() -> list:
    return list(get_redis_client().smembers("sentry:digest_pending"))


def mark_digested(ids: list) -> None:
    if ids:
        get_redis_client().srem("sentry:digest_pending", *ids)
