"""Hermes's case diary — append-only record of every analysis, for future RL."""
import logging
from app.services.supabase_client import get_supabase_client

logger = logging.getLogger(__name__)


def record_episode(report_id: str, user_id: str, input: dict, steps: list, findings: dict) -> str:
    """Insert a diary episode; return its id (or '' on failure — never raises)."""
    try:
        client = get_supabase_client()
        res = client.table("hermes_episodes").insert({
            "report_id": report_id,
            "user_id": user_id,
            "input": input,
            "steps": steps,
            "findings": findings,
        }).execute()
        return (res.data or [{}])[0].get("id", "")
    except Exception as e:
        logger.warning(f"Hermes episode record failed for report {report_id}: {e}")
        return ""


def record_feedback(episode_id: str, signal: dict) -> bool:
    """Merge a feedback signal into the episode's outcome (RL training data)."""
    if not episode_id:
        return False
    try:
        client = get_supabase_client()
        existing = client.table("hermes_episodes").select("outcome").eq("id", episode_id).execute()
        current = (existing.data or [{}])[0].get("outcome") or {}
        current.update(signal)
        client.table("hermes_episodes").update({"outcome": current}).eq("id", episode_id).execute()
        return True
    except Exception as e:
        logger.warning(f"Hermes feedback record failed for episode {episode_id}: {e}")
        return False
