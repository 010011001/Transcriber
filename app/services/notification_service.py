"""Service for creating and managing user notifications."""
import logging
from typing import Optional
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)


def create_notification(
    user_id: str,
    type: str,
    title: str,
    message: str,
    link: Optional[str] = None,
    dedup_key: Optional[str] = None,
) -> bool:
    """Insert a notification row for a user.

    Uses service role client which bypasses RLS,
    allowing inserts even though no INSERT policy exists for authenticated users.

    If ``dedup_key`` is given, it is appended to ``link`` as a stable per-event
    anchor (e.g. the payment_id), and an existing notification for this user
    with that SAME link is treated as a duplicate and the insert is skipped.
    This stops a re-loaded payment-result page (which re-runs verify) from
    creating the same notification twice, while still allowing two genuinely
    different failed payments (distinct payment_id) to each notify. No schema
    change is needed — the dedup anchor rides in the existing ``link`` column.
    """
    try:
        client = get_supabase_client()
        if dedup_key:
            sep = "&" if (link and "?" in link) else "?"
            link = f"{link or ''}{sep}ref={dedup_key}"
            existing = (
                client.table("notifications")
                .select("id")
                .eq("user_id", user_id)
                .eq("link", link)
                .limit(1)
                .execute()
            )
            if existing.data:
                logger.info(f"Notification deduped for user {user_id} (ref={dedup_key}): {title}")
                return True
        client.table("notifications").insert({
            "user_id": user_id,
            "type": type,
            "title": title,
            "message": message,
            "link": link,
        }).execute()
        logger.info(f"Notification created for user {user_id}: {title}")
        return True
    except Exception as e:
        logger.warning(f"Failed to create notification for {user_id}: {e}")
        return False


def get_user_notifications(user_id: str, limit: int = 20) -> list:
    """Fetch recent notifications for a user."""
    try:
        client = get_supabase_client()
        result = client.table("notifications") \
            .select("*") \
            .eq("user_id", user_id) \
            .order("created_at", desc=True) \
            .limit(limit) \
            .execute()
        return result.data or []
    except Exception as e:
        logger.warning(f"Failed to fetch notifications for {user_id}: {e}")
        return []


def mark_as_read(user_id: str, notification_id: Optional[str] = None) -> bool:
    """Mark one or all notifications as read."""
    try:
        client = get_supabase_client()
        query = client.table("notifications") \
            .update({"is_read": True}) \
            .eq("user_id", user_id)
        if notification_id:
            query = query.eq("id", notification_id)
        query.execute()
        return True
    except Exception as e:
        logger.warning(f"Failed to mark notifications as read: {e}")
        return False


def get_unread_count(user_id: str) -> int:
    """Get count of unread notifications."""
    try:
        client = get_supabase_client()
        result = client.table("notifications") \
            .select("id", count="exact") \
            .eq("user_id", user_id) \
            .eq("is_read", False) \
            .execute()
        return result.count or 0
    except Exception as e:
        logger.warning(f"Failed to get unread count for {user_id}: {e}")
        return 0


def clear_all_notifications(user_id: str) -> int:
    """Delete all notifications for a user."""
    try:
        client = get_supabase_client()
        result = client.table("notifications") \
            .delete() \
            .eq("user_id", user_id) \
            .execute()
        count = len(result.data) if result.data else 0
        logger.info(f"Cleared {count} notifications for user {user_id}")
        return count
    except Exception as e:
        logger.warning(f"Failed to clear notifications for {user_id}: {e}")
        return 0


def cleanup_old_notifications() -> int:
    """Delete notifications older than 30 days. Called from app startup."""
    try:
        from datetime import datetime, timezone, timedelta
        client = get_supabase_client()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        result = client.table("notifications") \
            .delete() \
            .lt("created_at", cutoff) \
            .execute()
        count = len(result.data) if result.data else 0
        if count:
            logger.info(f"Cleaned up {count} old notifications")
        return count
    except Exception as e:
        logger.warning(f"Failed to cleanup old notifications: {e}")
        return 0
