"""Capture + query Dodo disputes and refunds for admin investigation.

The Dodo webhook (app/routes/payments.py) calls record_dispute / record_refund;
the admin routes call the list/detail/summary helpers. user_id/email are
resolved from the disputed payment (payments.provider_session_id == payment_id)
so the admin can jump straight from a chargeback to the account. Recording is
best-effort and never raises into the webhook.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)

# Dispute statuses that mean the case is over (no more action possible).
TERMINAL = {"won", "lost", "accepted", "cancelled", "expired"}


def _g(obj, *names, default=None):
    """Read the first present attribute/key from a Dodo SDK object OR a dict."""
    for n in names:
        v = getattr(obj, n, None)
        if v is None and isinstance(obj, dict):
            v = obj.get(n)
        if v is not None:
            return v
    return default


def _to_float(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _resolve_user(payment_id: Optional[str]) -> Dict[str, Optional[str]]:
    """Find the account behind a disputed/refunded payment via the payments row."""
    if not payment_id:
        return {"user_id": None, "user_email": None}
    try:
        sb = get_supabase_client()
        pay = (sb.table("payments").select("user_id")
               .eq("provider_session_id", payment_id).limit(1).execute().data)
        if not pay:
            return {"user_id": None, "user_email": None}
        uid = pay[0].get("user_id")
        email = None
        if uid:
            prof = (sb.table("profiles").select("email").eq("id", uid)
                    .limit(1).execute().data)
            email = prof[0].get("email") if prof else None
        return {"user_id": uid, "user_email": email}
    except Exception as e:
        logger.warning(f"[dispute] user resolve failed for payment {payment_id}: {e}")
        return {"user_id": None, "user_email": None}


def record_dispute(event_type: str, data, event_id: str = "") -> None:
    """Upsert a dispute from a dispute.* webhook. Idempotent on dispute_id."""
    status = event_type.split(".", 1)[1] if "." in event_type else event_type
    dispute_id = _g(data, "dispute_id", "id")
    if not dispute_id:
        logger.error(f"[dispute] {event_type} missing dispute_id — skipping")
        return
    payment_id = _g(data, "payment_id")
    who = _resolve_user(payment_id)
    now = datetime.now(timezone.utc).isoformat()
    fields = {
        "payment_id": payment_id,
        "user_id": who["user_id"],
        "user_email": who["user_email"],
        "amount": _to_float(_g(data, "amount")),
        "currency": _g(data, "currency"),
        "reason": _g(data, "remarks", "reason"),
        "stage": str(_g(data, "dispute_stage", "stage") or "") or None,
        "status": status,
        "raw": _safe_raw(data),
        "updated_at": now,
    }
    if status in TERMINAL:
        fields["resolved_at"] = now
    try:
        sb = get_supabase_client()
        existing = (sb.table("disputes").select("id")
                    .eq("dispute_id", dispute_id).limit(1).execute().data)
        if existing:
            sb.table("disputes").update(fields).eq("dispute_id", dispute_id).execute()
        else:
            fields.update({"dispute_id": dispute_id, "opened_at": now})
            sb.table("disputes").insert(fields).execute()
        logger.info(f"[dispute] recorded {dispute_id} status={status} user={who['user_email']}")
    except Exception as e:
        logger.error(f"[dispute] failed to record {dispute_id}: {e}")


def record_refund(data, event_id: str = "", status: str = "succeeded") -> None:
    """Insert a refund from a refund.* webhook. Idempotent on refund_id."""
    refund_id = _g(data, "refund_id", "id")
    if not refund_id:
        logger.error("[refund] event missing refund_id — skipping")
        return
    payment_id = _g(data, "payment_id")
    who = _resolve_user(payment_id)
    row = {
        "refund_id": refund_id,
        "payment_id": payment_id,
        "user_id": who["user_id"],
        "user_email": who["user_email"],
        "amount": _to_float(_g(data, "amount")),
        "currency": _g(data, "currency"),
        "reason": _g(data, "reason", "remarks"),
        "status": status,
        "raw": _safe_raw(data),
    }
    try:
        sb = get_supabase_client()
        existing = (sb.table("refunds").select("id")
                    .eq("refund_id", refund_id).limit(1).execute().data)
        if existing:
            sb.table("refunds").update({"status": status, "amount": row["amount"]}
                                       ).eq("refund_id", refund_id).execute()
        else:
            sb.table("refunds").insert(row).execute()
        logger.info(f"[refund] recorded {refund_id} status={status} user={who['user_email']}")
    except Exception as e:
        logger.error(f"[refund] failed to record {refund_id}: {e}")


def _safe_raw(data) -> Optional[dict]:
    """Best-effort JSON snapshot of the event object for the audit trail."""
    try:
        if hasattr(data, "model_dump"):
            return data.model_dump(mode="json")
        if isinstance(data, dict):
            return data
        return {k: getattr(data, k) for k in dir(data)
                if not k.startswith("_") and not callable(getattr(data, k, None))}
    except Exception:
        return None


# ── Admin queries ───────────────────────────────────────────────────────────

def list_disputes(status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    sb = get_supabase_client()
    q = sb.table("disputes").select(
        "id,dispute_id,payment_id,user_id,user_email,amount,currency,reason,"
        "stage,status,opened_at,resolved_at,created_at")
    if status == "open":
        q = q.not_.in_("status", list(TERMINAL))
    elif status:
        q = q.eq("status", status)
    return q.order("created_at", desc=True).limit(limit).execute().data or []


def get_dispute(dispute_id: str) -> Optional[Dict[str, Any]]:
    res = (get_supabase_client().table("disputes").select("*")
           .eq("dispute_id", dispute_id).limit(1).execute().data)
    return res[0] if res else None


def disputes_summary() -> Dict[str, Any]:
    """Counts by open/won/lost + $ at risk (open disputes) for the Overview tile."""
    rows = (get_supabase_client().table("disputes")
            .select("status,amount").limit(1000).execute().data) or []
    open_rows = [r for r in rows if r.get("status") not in TERMINAL]
    return {
        "total": len(rows),
        "open": len(open_rows),
        "won": sum(1 for r in rows if r.get("status") == "won"),
        "lost": sum(1 for r in rows if r.get("status") == "lost"),
        "amount_at_risk": round(sum(float(r.get("amount") or 0) for r in open_rows), 2),
    }


def refunds_summary() -> Dict[str, Any]:
    rows = (get_supabase_client().table("refunds").select("amount,status")
            .eq("status", "succeeded").limit(1000).execute().data) or []
    return {"count": len(rows),
            "amount": round(sum(float(r.get("amount") or 0) for r in rows), 2)}


def user_disputes(user_id: str) -> List[Dict[str, Any]]:
    return (get_supabase_client().table("disputes")
            .select("dispute_id,payment_id,amount,currency,reason,stage,status,"
                    "opened_at,resolved_at,created_at")
            .eq("user_id", user_id).order("created_at", desc=True)
            .limit(50).execute().data) or []


def user_refunds(user_id: str) -> List[Dict[str, Any]]:
    return (get_supabase_client().table("refunds")
            .select("refund_id,payment_id,amount,currency,reason,status,created_at")
            .eq("user_id", user_id).order("created_at", desc=True)
            .limit(50).execute().data) or []
