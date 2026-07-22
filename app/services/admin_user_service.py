"""Admin account management — all mutating actions are audited."""
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone, timedelta

from app.services.supabase_client import get_supabase_client
from app.services.admin_audit_service import record_audit

logger = logging.getLogger(__name__)

_EDITABLE = (
    "subscription_tier", "free_credits",
    "sub_credits", "addon_credits", "trial_credits",
    "sub_status", "sub_renews_at",
)


def _profile(user_id: str) -> Optional[Dict[str, Any]]:
    res = get_supabase_client().table("profiles").select("*").eq("id", user_id).limit(1).execute()
    return res.data[0] if res.data else None


def update_account(admin_email: str, user_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    allowed = {k: fields[k] for k in _EDITABLE if k in fields}
    if not allowed:
        raise ValueError("No editable fields provided")
    before = _profile(user_id)
    if before is None:
        raise ValueError("User not found")
    res = get_supabase_client().table("profiles").update(allowed).eq("id", user_id).execute()
    after = res.data[0] if res.data else None
    record_audit(admin_email, "update_account", user_id,
                 {k: before.get(k) for k in allowed}, allowed)
    return after


def set_suspended(admin_email: str, user_id: str, suspended: bool) -> Dict[str, Any]:
    res = get_supabase_client().table("profiles").update({"suspended": suspended}).eq("id", user_id).execute()
    if not res.data:
        raise ValueError("User not found")
    record_audit(admin_email, "suspend" if suspended else "unsuspend", user_id, None, {"suspended": suspended})
    return res.data[0]


def grant_trial(admin_email: str, user_id: str, days: int) -> Dict[str, Any]:
    ends = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    res = get_supabase_client().table("profiles").update({"trial_ends_at": ends}).eq("id", user_id).execute()
    if not res.data:
        raise ValueError("User not found")
    record_audit(admin_email, "grant_trial", user_id, None, {"trial_ends_at": ends, "days": days})
    return res.data[0]


def reset_password(admin_email: str, user_id: str, new_password: str) -> None:
    # Supabase service-role admin API
    get_supabase_client().auth.admin.update_user_by_id(user_id, {"password": new_password})
    record_audit(admin_email, "reset_password", user_id, None, {"changed": True})


def delete_user(admin_email: str, user_id: str) -> None:
    sb = get_supabase_client()
    record_audit(admin_email, "delete_user", user_id, _profile(user_id), None)
    try:
        sb.auth.admin.delete_user(user_id)
    except Exception as e:
        logger.warning(f"auth delete failed for {user_id} (continuing): {e}")
    sb.table("profiles").delete().eq("id", user_id).execute()


def get_payments(user_id: str) -> List[Dict[str, Any]]:
    res = (get_supabase_client().table("payments")
           .select("created_at,label,amount_usd,status,provider_event_id,"
                   "provider_session_id,payment_provider,type")
           .eq("user_id", user_id).order("created_at", desc=True).limit(100).execute())
    return res.data or []
