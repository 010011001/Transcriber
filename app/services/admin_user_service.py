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


ADMIN_GRANT_DAYS = 30


def _coerce_subscription_state(allowed: Dict[str, Any], before: Dict[str, Any]) -> None:
    """Make an admin-set PAID tier survive the next profile read.

    Without this, setting a tier from the admin panel silently un-does itself.
    normalize_profile_row lazily expires any paid tier whose sub_renews_at is in
    the past, with NO grace unless sub_status == 'active':

        tier='pro' + sub_status='expired' + sub_renews_at=<yesterday>
            -> next read downgrades straight back to free and zeroes sub_credits

    The admin UI only ever sent tier + credit balances, so promoting a
    previously-lapsed account looked like it worked (the write and the audit row
    both succeeded) and had reverted before the page refreshed. Reported
    2026-08-04; the account had sub_renews_at two days in the past.

    So a paid tier gets a coherent subscription alongside it. An admin who
    passes sub_status / sub_renews_at explicitly still wins — this only fills
    what was NOT specified, and only extends a renewal date that is missing or
    already past, so it never shortens a genuine subscription.

    'free' is deliberately left alone: normalize_profile_row ignores non-paid
    tiers, so there is nothing to fix, and blanking a real subscriber's dates
    because someone corrected a tier would destroy billing history.
    """
    from app.services.tiers import PAID_TIERS

    tier = allowed.get("subscription_tier")
    if tier not in PAID_TIERS:
        return

    if "sub_status" not in allowed and before.get("sub_status") != "active":
        allowed["sub_status"] = "active"

    if "sub_renews_at" not in allowed:
        now = datetime.now(timezone.utc)
        existing = before.get("sub_renews_at")
        parsed = None
        if existing:
            try:
                parsed = datetime.fromisoformat(str(existing).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                parsed = None
        if parsed is None or parsed <= now:
            allowed["sub_renews_at"] = (now + timedelta(days=ADMIN_GRANT_DAYS)).isoformat()


def update_account(admin_email: str, user_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    allowed = {k: fields[k] for k in _EDITABLE if k in fields}
    if not allowed:
        raise ValueError("No editable fields provided")
    before = _profile(user_id)
    if before is None:
        raise ValueError("User not found")
    _coerce_subscription_state(allowed, before)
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
