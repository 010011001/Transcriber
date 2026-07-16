"""Builds the reporter-scoped, read-only context + data tools lent to Hermes."""
import logging
from app.services.user_service import get_user_profile
from app.services.redis_service import get_redis_client

logger = logging.getLogger(__name__)


def get_recent_tasks_for_user(user_id: str, limit: int = 10) -> list:
    """Recent task summaries for this user from Redis task hashes (read-only)."""
    try:
        client = get_redis_client()
        out = []
        for key in client.scan_iter(match="task:*", count=200):
            task = client.hgetall(key)
            if task.get("user_id") == user_id:
                out.append({
                    "task_id": task.get("task_id") or key.split(":", 1)[-1],
                    "status": task.get("status"),
                    "error": task.get("error"),
                    "source_name": task.get("source_name"),
                })
            if len(out) >= limit:
                break
        return out
    except Exception as e:
        logger.warning(f"get_recent_tasks_for_user failed for {user_id}: {e}")
        return []


def get_task_for_user(user_id: str, task_id: str) -> dict:
    """Full task hash, only if it belongs to this user (read-only)."""
    try:
        client = get_redis_client()
        task = client.hgetall(f"task:{task_id}")
        if task.get("user_id") != user_id:
            return {}
        return task
    except Exception as e:
        logger.warning(f"get_task_for_user failed for {user_id}/{task_id}: {e}")
        return {}


def build_context(report: dict) -> dict:
    user_id = report["user_id"]
    try:
        account = get_user_profile(user_id)
        account_state = {
            "subscription_tier": account.get("subscription_tier"),
            "sub_status": account.get("sub_status"),
            "free_credits": account.get("free_credits"),
            "sub_credits": account.get("sub_credits"),
            "addon_credits": account.get("addon_credits"),
            "trial_credits": account.get("trial_credits"),
        }
    except Exception:
        account_state = {}
    return {
        "category": report.get("category"),
        "what_doing": report.get("what_doing"),
        "what_wrong": report.get("what_wrong"),
        "what_expected": report.get("what_expected"),
        "page_url": report.get("page_url"),
        "client_errors": report.get("client_errors") or [],
        "recent_tasks": get_recent_tasks_for_user(user_id),
        "account_state": account_state,
    }


def build_data_tools(user_id: str) -> dict:
    """Read-only callbacks pinned to user_id. The only follow-up Hermes can make."""
    return {
        "get_task_detail": lambda task_id: get_task_for_user(user_id, task_id),
    }
