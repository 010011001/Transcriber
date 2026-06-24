"""Sentry check registry. Each check returns an Incident or None. Read-only."""
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import httpx

from app.services.redis_service import get_redis_client
from app.services.supabase_client import get_supabase_client
from hermes.sentry.settings import scfg

logger = logging.getLogger(__name__)


@dataclass
class Incident:
    check_key: str
    category: str
    severity: str  # low|medium|high|critical
    title: str
    detail: str
    metric: dict = field(default_factory=dict)


@dataclass
class Check:
    key: str
    category: str
    run: Callable[[], Optional["Incident"]]


REGISTRY: list = []


def check(key: str, category: str):
    def deco(fn):
        REGISTRY.append(Check(key=key, category=category, run=fn))
        return fn
    return deco


def run_check_safely(chk: Check) -> Optional[Incident]:
    try:
        return chk.run()
    except Exception as e:
        logger.warning(f"sentry check '{chk.key}' raised: {e}")
        return None


# ── pipeline ──────────────────────────────────────────────
@check("stuck_pending_tasks", "pipeline")
def _stuck_pending_tasks() -> Optional[Incident]:
    r = get_redis_client()
    now = time.time()
    limit = scfg()["stuck_pending_sec"]
    stuck = []
    for key in r.scan_iter(match="task:*", count=300):
        h = r.hgetall(key)
        if h.get("status") == "pending":
            try:
                if now - float(h.get("created_at") or now) > limit:
                    stuck.append(h.get("task_id") or key.split(":", 1)[-1])
            except (TypeError, ValueError):
                pass
    if stuck:
        return Incident("stuck_pending_tasks", "pipeline", "high",
                        "Transcriptions stuck pending",
                        f"{len(stuck)} task(s) pending > {limit}s and not processing.",
                        {"count": len(stuck), "task_ids": stuck[:10]})
    return None


@check("failed_task_spike", "pipeline")
def _failed_task_spike() -> Optional[Incident]:
    r = get_redis_client()
    n = 0
    for key in r.scan_iter(match="task:*", count=300):
        if r.hget(key, "status") == "failed":
            n += 1
    thresh = scfg()["failed_spike"]
    if n > thresh:
        return Incident("failed_task_spike", "pipeline", "medium",
                        "Elevated failed transcriptions",
                        f"{n} failed tasks present (> {thresh}).", {"count": n})
    return None


@check("inflight_mismatch", "pipeline")
def _inflight_mismatch() -> Optional[Incident]:
    r = get_redis_client()
    now = time.time()
    phantom = []
    for tid in r.smembers("queue:inflight"):
        h = r.hgetall(f"task:{tid}")
        st = h.get("status")
        age = now - float(h.get("created_at") or now) if h.get("created_at") else 1e9
        if st != "processing" and age > 600:
            phantom.append(tid)
    if phantom:
        return Incident("inflight_mismatch", "pipeline", "medium",
                        "Phantom inflight entries",
                        f"{len(phantom)} inflight task(s) not actually processing.",
                        {"count": len(phantom)})
    return None


# ── infra ─────────────────────────────────────────────────
def _deploy_in_progress() -> bool:
    """Single source of truth for 'is a deploy/restart happening right now?'.

    deploy.sh sets sentry:deploy_in_progress with a TTL that outlives the full
    container-restart ripple, and lets it EXPIRE rather than deleting it early.
    Every infra check consults this so a rolling restart never pages us — the
    workers being briefly down / the public endpoint briefly unreachable during
    a deploy is expected, not an incident.
    """
    try:
        return bool(get_redis_client().get("sentry:deploy_in_progress"))
    except Exception:
        return False


def _probe_once() -> list:
    targets = ["https://api.soundinked.com/health", "https://soundinked.com/"]
    bad = []
    for url in targets:
        try:
            if httpx.get(url, timeout=10).status_code != 200:
                bad.append(url)
        except Exception:
            bad.append(url)
    return bad


@check("external_health_probe", "infra")
def _external_health_probe() -> Optional[Incident]:
    bad = _probe_once()
    if not bad:
        return None
    # Confirm before declaring critical: a single failed probe can just be a
    # container mid-recreate during a deploy. Re-check once after a short
    # delay; only alert if it's still down.
    time.sleep(5)
    bad = _probe_once()
    if not bad:
        return None

    if _deploy_in_progress():
        return Incident("external_health_probe", "infra", "medium",
                        "Public endpoint unhealthy during deploy",
                        f"Non-200 / unreachable: {', '.join(bad)} — a deploy is in "
                        f"progress on EC2 (sentry:deploy_in_progress set); likely a "
                        f"container restart, not an infra failure.",
                        {"urls": bad, "deploy_in_progress": True})

    return Incident("external_health_probe", "infra", "critical",
                    "Public endpoint unhealthy",
                    f"Non-200 / unreachable: {', '.join(bad)} (confirmed on retry, "
                    f"no deploy in progress).", {"urls": bad, "deploy_in_progress": False})


def _count_live_workers():
    from app.celery_app import celery_app
    try:
        pong = celery_app.control.inspect(timeout=5).ping() or {}
    except Exception:
        pong = {}
    names = list(pong.keys())
    workers = [n for n in names if "worker-" in n and "hermes" not in n]
    hermes_up = any("hermes-worker" in n for n in names)
    return len(workers), hermes_up


@check("worker_liveness", "infra")
def _worker_liveness() -> Optional[Incident]:
    n_workers, hermes_up = _count_live_workers()
    min_w = scfg()["min_workers"]
    if n_workers >= min_w and hermes_up:
        return None

    # Confirm before paging: a rolling restart (deploy) takes the whole fleet
    # down for a few seconds. Re-check once after a short delay; if it recovers,
    # it was just a restart settling, not an outage.
    time.sleep(5)
    n_workers, hermes_up = _count_live_workers()
    if n_workers >= min_w and hermes_up:
        return None

    if _deploy_in_progress():
        return Incident("worker_liveness", "infra", "medium",
                        "Workers restarting during deploy",
                        f"{n_workers}/{min_w} transcription workers; "
                        f"hermes-worker={'up' if hermes_up else 'DOWN'} — a deploy is "
                        f"in progress on EC2; the fleet is mid-restart, not an outage.",
                        {"workers": n_workers, "hermes_up": hermes_up,
                         "deploy_in_progress": True})

    return Incident("worker_liveness", "infra", "critical", "Workers missing",
                    f"{n_workers}/{min_w} transcription workers; "
                    f"hermes-worker={'up' if hermes_up else 'DOWN'} (confirmed on retry, "
                    f"no deploy in progress).",
                    {"workers": n_workers, "hermes_up": hermes_up,
                     "deploy_in_progress": False})


@check("redis_reachable", "infra")
def _redis_reachable() -> Optional[Incident]:
    try:
        get_redis_client().ping()
        return None
    except Exception as e:
        return Incident("redis_reachable", "infra", "critical", "Redis unreachable",
                        f"Redis ping failed: {e}", {})


# ── resource ──────────────────────────────────────────────
@check("key_pool_health", "resource")
def _key_pool_health() -> Optional[Incident]:
    # Best-effort: hit internal workers health; degrade gracefully if shape differs.
    try:
        data = httpx.get("https://api.soundinked.com/api/workers/health", timeout=10).json()
    except Exception:
        return None
    banned = 0
    try:
        for w in (data.get("workers") or data.get("pools") or []):
            banned += int(w.get("banned_keys", 0) or 0)
    except Exception:
        return None
    if banned >= 3:
        return Incident("key_pool_health", "resource", "high", "Key pool degraded",
                        f"{banned} keys banned/exhausted across pools.", {"banned": banned})
    return None


# ── business ──────────────────────────────────────────────
@check("payment_failures", "business")
def _payment_failures() -> Optional[Incident]:
    from datetime import datetime, timezone, timedelta
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    try:
        res = (get_supabase_client().table("payments")
               .select("id", count="exact").eq("status", "failed")
               .gte("created_at", since).execute())
        n = res.count or 0
    except Exception:
        return None  # table/columns absent -> degrade silently
    thresh = scfg()["payment_fails"]
    if n > thresh:
        return Incident("payment_failures", "business", "high", "Payment failures",
                        f"{n} failed payments in the last hour (> {thresh}).", {"count": n})
    return None


@check("upload_abuse", "business")
def _upload_abuse() -> Optional[Incident]:
    r = get_redis_client()
    now = time.time()
    counts: dict = {}
    for key in r.scan_iter(match="task:*", count=300):
        h = r.hgetall(key)
        try:
            if now - float(h.get("created_at") or 0) < 900:  # last 15 min
                counts[h.get("user_id")] = counts.get(h.get("user_id"), 0) + 1
        except (TypeError, ValueError):
            pass
    thresh = scfg()["abuse_tasks"]
    hot = [(u, c) for u, c in counts.items() if u and c > thresh]
    if hot:
        u, c = max(hot, key=lambda x: x[1])
        return Incident("upload_abuse", "business", "medium", "Possible upload abuse",
                        f"User {u} submitted {c} tasks in 15 min (> {thresh}).",
                        {"user_id": u, "count": c})
    return None
