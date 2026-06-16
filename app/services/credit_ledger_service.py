"""Credit ledger — append-only record of every balance change.

Single source of truth for the per-user dispute view: every deduction
(transcription) and addition (purchase, trial grant, daily reset, admin
adjustment) is recorded here with a running balance_after.
"""
import logging
from typing import Optional, Dict, Any, List

from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)


def record_transaction(user_id: str, delta: float, reason: str,
                       balance_after: Optional[float] = None,
                       metadata: Optional[Dict[str, Any]] = None) -> None:
    """Append a credit transaction. Never raises — ledger writes are best-effort."""
    try:
        get_supabase_client().table("credit_transactions").insert({
            "user_id": user_id,
            "delta": delta,
            "reason": reason,
            "balance_after": balance_after,
            "metadata": metadata or {},
        }).execute()
    except Exception as e:
        logger.error(f"Failed to record credit transaction for {user_id}: {e}")


def get_user_ledger(user_id: str, days: int = 30) -> List[Dict[str, Any]]:
    """Return the user's ledger entries for the last `days` days, newest first."""
    from datetime import datetime, timezone, timedelta
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    try:
        res = (get_supabase_client().table("credit_transactions")
               .select("delta,reason,balance_after,metadata,created_at")
               .eq("user_id", user_id)
               .gte("created_at", since)
               .order("created_at", desc=True)
               .limit(500)
               .execute())
        return res.data or []
    except Exception as e:
        logger.error(f"Failed to fetch ledger for {user_id}: {e}")
        return []
