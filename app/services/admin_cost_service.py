"""Read/write the single-row admin_cost_config (editable cost rates)."""
import logging
from typing import Dict, Any

from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)

DEFAULTS = {
    "stripe_pct": 0.029,
    "stripe_flat": 0.30,
    "groq_usd_per_1k_tokens": 0.0,
    "ollama_usd_per_1k_tokens": 0.0,
    "monthly_infra_usd": 0.0,
}


def get_costs() -> Dict[str, Any]:
    try:
        res = get_supabase_client().table("admin_cost_config").select("*").eq("id", 1).limit(1).execute()
        if res.data:
            row = res.data[0]
            return {**DEFAULTS, **{k: float(row[k]) for k in DEFAULTS if row.get(k) is not None}}
    except Exception as e:
        logger.error(f"get_costs failed: {e}")
    return dict(DEFAULTS)


def update_costs(values: Dict[str, Any]) -> Dict[str, Any]:
    clean = {k: float(v) for k, v in values.items() if k in DEFAULTS}
    if clean:
        from datetime import datetime, timezone
        clean["updated_at"] = datetime.now(timezone.utc).isoformat()
        get_supabase_client().table("admin_cost_config").update(clean).eq("id", 1).execute()
    return get_costs()
