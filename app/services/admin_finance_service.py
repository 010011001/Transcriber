"""Real P&L from payments + transcriptions, using editable cost rates."""
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List

from app.services.supabase_client import get_supabase_client
from app.services.admin_cost_service import get_costs

logger = logging.getLogger(__name__)


def _window_start(window: str) -> datetime:
    now = datetime.now(timezone.utc)
    if window == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if window == "month":
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return now - timedelta(days=30)  # "30d" / default


def get_pnl(window: str = "month") -> Dict[str, Any]:
    sb = get_supabase_client()
    costs = get_costs()
    start = _window_start(window).isoformat()

    pays = (sb.table("payments").select("amount_usd,type,status,created_at")
            .gte("created_at", start).execute().data or [])
    succeeded = [p for p in pays if p.get("status") == "succeeded"]
    refunds = [p for p in pays if p.get("status") in ("failed", "expired", "refunded")]

    revenue = sum(float(p.get("amount_usd") or 0) for p in succeeded)
    rev_plans = sum(float(p.get("amount_usd") or 0) for p in succeeded if p.get("type") == "plan")
    rev_bundles = sum(float(p.get("amount_usd") or 0) for p in succeeded if p.get("type") == "bundle")
    stripe_fees = sum(float(p.get("amount_usd") or 0) * costs["stripe_pct"] + costs["stripe_flat"]
                      for p in succeeded)

    trs = (sb.table("transcriptions").select("groq_tokens,ollama_tokens,created_at")
           .gte("created_at", start).execute().data or [])
    groq_tokens = sum(int(t.get("groq_tokens") or 0) for t in trs)
    ollama_tokens = sum(int(t.get("ollama_tokens") or 0) for t in trs)
    groq_cost = groq_tokens / 1000.0 * costs["groq_usd_per_1k_tokens"]
    ollama_cost = ollama_tokens / 1000.0 * costs["ollama_usd_per_1k_tokens"]

    days = max(1, (datetime.now(timezone.utc) - _window_start(window)).days or 1)
    infra = costs["monthly_infra_usd"] * (days / 30.0)

    expenses = stripe_fees + groq_cost + ollama_cost + infra
    return {
        "window": window,
        "revenue": round(revenue, 2),
        "revenue_breakdown": {"plans": round(rev_plans, 2), "bundles": round(rev_bundles, 2)},
        "expenses": round(expenses, 2),
        "expense_breakdown": {
            "stripe_fees": round(stripe_fees, 2),
            "groq": round(groq_cost, 2),
            "ollama": round(ollama_cost, 2),
            "infra": round(infra, 2),
        },
        "net_profit": round(revenue - expenses, 2),
        "margin_pct": round((revenue - expenses) / revenue * 100, 1) if revenue else 0.0,
        "payment_count": len(succeeded),
        "refunds_warning": {
            "count": len(refunds),
            "amount": round(sum(float(p.get("amount_usd") or 0) for p in refunds), 2),
        },
        "rates_set": any(costs[k] for k in
                         ("groq_usd_per_1k_tokens", "ollama_usd_per_1k_tokens", "monthly_infra_usd")),
    }


def get_trends(days: int = 30) -> List[Dict[str, Any]]:
    sb = get_supabase_client()
    costs = get_costs()
    start = (datetime.now(timezone.utc) - timedelta(days=days)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    buckets = {(start + timedelta(days=i)).date().isoformat(): {"revenue": 0.0, "expenses": 0.0}
               for i in range(days)}

    for p in (sb.table("payments").select("amount_usd,status,created_at")
              .gte("created_at", start.isoformat()).execute().data or []):
        if p.get("status") != "succeeded":
            continue
        d = (p.get("created_at") or "")[:10]
        if d in buckets:
            amt = float(p.get("amount_usd") or 0)
            buckets[d]["revenue"] += amt
            buckets[d]["expenses"] += amt * costs["stripe_pct"] + costs["stripe_flat"]

    for t in (sb.table("transcriptions").select("groq_tokens,ollama_tokens,created_at")
              .gte("created_at", start.isoformat()).execute().data or []):
        d = (t.get("created_at") or "")[:10]
        if d in buckets:
            buckets[d]["expenses"] += (int(t.get("groq_tokens") or 0) / 1000.0 * costs["groq_usd_per_1k_tokens"]
                                       + int(t.get("ollama_tokens") or 0) / 1000.0 * costs["ollama_usd_per_1k_tokens"])

    daily_infra = costs["monthly_infra_usd"] / 30.0
    out = []
    for d in sorted(buckets):
        b = buckets[d]
        exp = b["expenses"] + daily_infra
        out.append({"date": d, "revenue": round(b["revenue"], 2),
                    "expenses": round(exp, 2), "profit": round(b["revenue"] - exp, 2)})
    return out
