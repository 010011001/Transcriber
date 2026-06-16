"""Admin action audit trail — who changed what, when."""
import logging
from typing import Optional, Dict, Any, List

from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)


def record_audit(admin_email: str, action: str, target_user_id: Optional[str] = None,
                 before: Optional[Dict] = None, after: Optional[Dict] = None) -> None:
    """Append an audit entry. Best-effort — never raises into request flow."""
    try:
        get_supabase_client().table("admin_audit_log").insert({
            "admin_email": admin_email,
            "action": action,
            "target_user_id": target_user_id,
            "before": before,
            "after": after,
        }).execute()
    except Exception as e:
        logger.error(f"record_audit failed: {e}")


def get_audit_log(limit: int = 100) -> List[Dict[str, Any]]:
    try:
        res = (get_supabase_client().table("admin_audit_log").select("*")
               .order("created_at", desc=True).limit(limit).execute())
        return res.data or []
    except Exception as e:
        logger.error(f"get_audit_log failed: {e}")
        return []
