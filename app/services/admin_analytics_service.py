"""Overview KPIs from durable sources + live presence + pool alerts."""
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any

from app.services.supabase_client import get_supabase_client
from app.services.presence_service import count_online
from app.services.admin_finance_service import get_pnl

logger = logging.getLogger(__name__)


def get_overview() -> Dict[str, Any]:
    sb = get_supabase_client()
    now = datetime.now(timezone.utc)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    day_ago = (now - timedelta(days=1)).isoformat()

    pnl = get_pnl("today")

    try:
        signups = sb.table("profiles").select("count").gte("created_at", today).execute()
        signups_today = signups.data[0]["count"] if signups.data else 0
    except Exception:
        signups_today = 0

    try:
        act = sb.table("transcriptions").select("user_id").gte("created_at", day_ago).execute()
        active_24h = len({r["user_id"] for r in (act.data or []) if r.get("user_id")})
    except Exception:
        active_24h = 0

    try:
        failed = sb.table("transcriptions").select("count").eq("status", "failed").gte("created_at", today).execute()
        failed_today = failed.data[0]["count"] if failed.data else 0
    except Exception:
        failed_today = 0

    banned = 0
    try:
        from app.services.groq_key_pool import GroqKeyPool
        from app.services.ollama_key_pool import OllamaKeyPool
        gp = GroqKeyPool().get_pool_status()
        op = OllamaKeyPool().get_stats()
        banned = int(gp.get("banned", 0)) + int(op.get("banned", 0))
    except Exception:
        pass

    return {
        "revenue_today": pnl["revenue"],
        "jobs_today_payments": pnl["payment_count"],
        "net_profit_today": pnl["net_profit"],
        "margin_pct": pnl["margin_pct"],
        "online_now": count_online(),
        "signups_today": signups_today,
        "active_users_24h": active_24h,
        "failed_jobs_today": failed_today,
        "banned_keys": banned,
    }
