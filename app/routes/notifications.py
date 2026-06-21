"""Notification routes."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from typing import Optional
from app.middleware.auth import require_auth
from app.services.notification_service import (
    create_notification,
    get_user_notifications,
    mark_as_read,
    get_unread_count,
    clear_all_notifications,
)

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class CreateNotificationRequest(BaseModel):
    type: str
    title: str
    message: str
    link: Optional[str] = None
    # Optional per-event anchor (e.g. a payment_id). When set, repeated creates
    # for the same key are deduped so a page reload can't double-notify.
    dedup_key: Optional[str] = None


@router.get("")
async def list_notifications(user=Depends(require_auth)):
    """Get recent notifications and unread count for the current user."""
    user_id = user["sub"]
    notifications = get_user_notifications(user_id)
    unread = get_unread_count(user_id)
    return {"notifications": notifications, "unread_count": unread}


@router.post("")
async def create_user_notification(body: CreateNotificationRequest, user=Depends(require_auth)):
    """Create a notification for the current user (persisted to DB)."""
    user_id = user["sub"]
    success = create_notification(
        user_id=user_id,
        type=body.type,
        title=body.title,
        message=body.message,
        link=body.link,
        dedup_key=body.dedup_key,
    )
    return {"success": success}


@router.post("/read")
async def mark_all_read(user=Depends(require_auth)):
    """Mark all notifications as read for the current user."""
    mark_as_read(user["sub"])
    return {"success": True}


@router.post("/read/{notification_id}")
async def mark_one_read(notification_id: str, user=Depends(require_auth)):
    """Mark a single notification as read."""
    mark_as_read(user["sub"], notification_id)
    return {"success": True}


@router.delete("")
async def clear_notifications(user=Depends(require_auth)):
    """Delete all notifications for the current user."""
    count = clear_all_notifications(user["sub"])
    return {"success": True, "deleted": count}
