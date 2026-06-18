"""Sentry sweep: run checks, dedup, store, route alerts; plus the digest."""
import logging
from hermes.sentry.checks import REGISTRY, run_check_safely
from hermes.sentry import incidents, alerting
from hermes.sentry.explain import explain
from hermes.sentry.settings import scfg

logger = logging.getLogger(__name__)


def run_sweep() -> None:
    if not scfg().get("enabled", True):
        return
    seen = set()
    for chk in list(REGISTRY):
        inc = run_check_safely(chk)
        if not inc:
            continue
        seen.add(chk.key)
        if not incidents.should_alert(chk.key, inc.severity):
            continue
        inc_id = incidents.record(inc)
        rec = incidents.recall(inc)
        if inc.severity in ("high", "critical"):
            alerting.send_incident(inc, explain(inc, rec), rec)
        else:
            incidents.mark_for_digest(inc_id)
        incidents.open_incident(chk.key, inc.severity)
    # Resolutions: any previously-active check that did NOT fire this sweep.
    for key in incidents.active_keys():
        if key not in seen:
            incidents.resolve(key)
            alerting.send_resolution(key)


def run_digest() -> None:
    if not scfg().get("enabled", True):
        return
    ids = incidents.pending_digest()
    if not ids:
        return
    try:
        res = (incidents.get_supabase_client().table("hermes_incidents")
               .select("title, detail, severity").in_("id", ids).execute())
        alerting.send_digest(res.data or [])
    except Exception as e:
        logger.warning(f"digest fetch failed: {e}")
    incidents.mark_digested(ids)
