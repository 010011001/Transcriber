"""Sentry check registry. Each check returns an Incident or None. Read-only."""
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import httpx

from app.services.supabase_client import get_supabase_client
from hermes.sentry.rediscli import sentry_redis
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
    """Work that reached the queue and never moved.

    A task at step='uploading' is NOT this. It was created when the browser
    began uploading, so a closed tab or a dropped connection strands one — the
    file never arrives and no worker ever sees it. There is nothing to fix at
    3am, and treating it as a pipeline failure paged HIGH every 30 minutes for
    a week off one abandoned screen recording (2026-08-05). Those are swept
    into 'failed' after STRANDED_UPLOAD_TIMEOUT_SEC by upload_sweeper instead.

    They are still counted: a *rising* number of abandoned uploads means the
    upload path itself is broken, which is worth knowing — just at a severity
    that reflects "look at this today", not "wake up".
    """
    r = sentry_redis()
    now = time.time()
    limit = scfg()["stuck_pending_sec"]
    stuck, abandoned = [], []
    for key in r.scan_iter(match="task:*", count=300):
        h = r.hgetall(key)
        if h.get("status") != "pending":
            continue
        try:
            if now - float(h.get("created_at") or now) <= limit:
                continue
        except (TypeError, ValueError):
            continue
        task_id = h.get("task_id") or key.split(":", 1)[-1]
        (abandoned if h.get("step") == "uploading" else stuck).append(task_id)

    if stuck:
        return Incident("stuck_pending_tasks", "pipeline", "high",
                        "Transcriptions stuck pending",
                        f"{len(stuck)} task(s) queued > {limit}s and not processing. "
                        f"These reached the queue, so a worker should have picked "
                        f"them up — check the workers and the broker.",
                        {"count": len(stuck), "task_ids": stuck[:10]})

    threshold = scfg().get("abandoned_uploads", 3)
    if len(abandoned) > threshold:
        return Incident("stuck_pending_tasks", "pipeline", "medium",
                        "Several uploads never finished",
                        f"{len(abandoned)} upload(s) were started and abandoned "
                        f"mid-transfer. One is a user closing a tab; this many "
                        f"suggests the upload path itself is failing.",
                        {"abandoned": len(abandoned), "task_ids": abandoned[:10]})
    return None


@check("failed_task_spike", "pipeline")
def _failed_task_spike() -> Optional[Incident]:
    r = sentry_redis()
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
    r = sentry_redis()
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
        return bool(sentry_redis().get("sentry:deploy_in_progress"))
    except Exception:
        return False


def _url_ok(url: str, timeout: float = 5.0) -> bool:
    """True if GET url returns 200. Any non-200/exception is a failure."""
    try:
        return httpx.get(url, timeout=timeout).status_code == 200
    except Exception:
        return False


# Number of consecutive origin failures (spaced by _PROBE_GAP_SEC) required
# before we call the app down. A single miss is never enough — that is what let
# a one-off blip page us.
_ORIGIN_STRIKES = 3
_PROBE_GAP_SEC = 5.0


@check("external_health_probe", "infra")
def _external_health_probe() -> Optional[Incident]:
    """Is the EC2 service itself up?

    We probe the ORIGIN directly (SENTRY_ORIGIN_HEALTH_URL, e.g.
    http://api:8002/health, reached inside the Docker network) — NOT the public
    Cloudflare URL. That isolates "our app is down" from "the Cloudflare edge had
    a slow moment", which is the false-alarm source after the tunnel→A-record
    migration (the public path now traverses the internet and jitters).

    Only a sustained origin failure (3 consecutive misses) pages critical. The
    public URL is a secondary signal: if the origin is healthy but the public URL
    is not, that's an edge/CDN issue → low severity (digest, no page).
    """
    from app.config import settings

    origin_url = settings.SENTRY_ORIGIN_HEALTH_URL
    public_url = settings.SENTRY_PUBLIC_HEALTH_URL

    # ── Origin: the authoritative "is our service up?" check ──────────────
    if origin_url:
        misses = 0
        for i in range(_ORIGIN_STRIKES):
            if _url_ok(origin_url):
                misses = 0
                break
            misses += 1
            if i < _ORIGIN_STRIKES - 1:
                time.sleep(_PROBE_GAP_SEC)

        if misses >= _ORIGIN_STRIKES:
            # The app itself is unreachable from inside EC2 — this is real.
            if _deploy_in_progress():
                return Incident("external_health_probe", "infra", "medium",
                                "Origin unhealthy during deploy",
                                f"{origin_url} failed {misses}× in a row — a deploy "
                                f"is in progress on EC2; the service is mid-restart, "
                                f"not a true outage.",
                                {"origin_url": origin_url, "deploy_in_progress": True})
            return Incident("external_health_probe", "infra", "critical",
                            "EC2 service unhealthy",
                            f"Origin {origin_url} returned non-200 / unreachable "
                            f"{misses}× consecutively from inside EC2 (this is the "
                            f"service itself, not the Cloudflare edge).",
                            {"origin_url": origin_url, "deploy_in_progress": False})

    # ── Public: secondary edge-reachability signal (origin is healthy here) ──
    # A public-only failure means our app is fine but Cloudflare couldn't reach
    # us cleanly. That's an edge blip — informational, never a page. Confirm once
    # to avoid flagging a single slow request.
    if public_url and not _url_ok(public_url, timeout=10) and not _deploy_in_progress():
        time.sleep(_PROBE_GAP_SEC)
        if not _url_ok(public_url, timeout=10):
            return Incident("external_health_probe", "infra", "low",
                            "Public edge unreachable (origin healthy)",
                            f"Origin is up, but {public_url} is not returning 200 "
                            f"via Cloudflare — likely a transient edge/CDN hop "
                            f"issue, not an app outage.",
                            {"public_url": public_url, "origin_healthy": True,
                             "deploy_in_progress": False})

    return None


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
        sentry_redis().ping()
        return None
    except Exception as e:
        return Incident("redis_reachable", "infra", "critical", "Redis unreachable",
                        f"Redis ping failed: {e}", {})


# ── resource ──────────────────────────────────────────────
@check("key_pool_health", "resource")
def _key_pool_health() -> Optional[Incident]:
    """Are we about to run out of provider keys?

    Reads the pool IN-PROCESS. It used to GET
    https://api.soundinked.com/api/workers/health, which could never work from
    inside the box: Cloudflare 403s the origin's own IP, and the internal URL
    needs auth (401). Both landed in `except: return None`, so this check had
    NEVER fired — the one thing watching for key exhaustion was itself dead
    (found 2026-08-04 while answering "what happens when the keys are full?").

    Groq is the pool that actually binds: 10 keys x GROQ_RPM_LIMIT is the
    ceiling for Whisper transcription AND Orpheus TTS together. Ollama and
    AssemblyAI expose no status API, so they are covered by their own probes in
    the dependency canary instead of being half-checked here.
    """
    try:
        from app.services.groq_key_pool import GroqKeyPool
        st = GroqKeyPool().get_pool_status()
        total = int(st.get("total_keys") or 0)
        available = int(st.get("available_keys") or 0)
        cooling = int(st.get("cooling_keys") or 0)
        banned = int(st.get("banned_keys") or 0)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"key_pool_health could not read the Groq pool: {e}")
        return None

    if not total:
        return Incident("key_pool_health", "resource", "critical",
                        "No Groq keys configured",
                        "The Groq pool is empty — transcription and TTS cannot run.",
                        {"total": 0})

    metric = {"total": total, "available": available,
              "cooling": cooling, "banned": banned}

    if available == 0:
        # Every key rate-limited at once: callers block on acquire_key until
        # their max_wait expires and then fail. Users see errors NOW.
        return Incident("key_pool_health", "resource", "critical",
                        "Groq key pool exhausted",
                        f"0 of {total} Groq keys are available "
                        f"({cooling} cooling, {banned} banned). Transcription and "
                        f"TTS are failing or stalling until a cooldown expires.",
                        metric)

    if banned:
        return Incident("key_pool_health", "resource", "high",
                        f"{banned} Groq key(s) banned",
                        f"{banned} of {total} keys are banned (auth or quota, not a "
                        f"transient 429). Capacity is permanently reduced until "
                        f"they are replaced. {available} still available.", metric)

    if available <= max(1, total // 4):
        return Incident("key_pool_health", "resource", "high",
                        "Groq key pool nearly exhausted",
                        f"Only {available} of {total} Groq keys are available "
                        f"({cooling} cooling). Headroom is nearly gone.", metric)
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


@check("dependency_canary", "resource")
def _dependency_canary() -> Optional[Incident]:
    """Read what the scheduled canary found when it actually called everyone.

    The failure class here is config-vs-reality drift, not an outage: a model
    retired, a key revoked, an endpoint renamed. Those are SILENT — our code
    catches the error and returns nothing — and they never fix themselves.
    So permanent failures page immediately; transient ones have to persist.
    """
    import json
    from app.services.dependency_canary import REDIS_STATE_KEY

    try:
        raw = sentry_redis().get(REDIS_STATE_KEY)
    except Exception:
        return None
    if not raw:
        return None  # never run yet (fresh deploy) — staleness needs a baseline
    try:
        st = json.loads(raw)
    except (TypeError, ValueError):
        return None

    results = st.get("results") or []
    permanent = [r for r in results if not r.get("ok") and r.get("kind") == "permanent"]
    persistent = [r for r in results if not r.get("ok") and r.get("kind") != "permanent"
                  and int(r.get("streak") or 0) >= scfg().get("canary_streak", 3)]

    if permanent:
        detail = "; ".join(f"{r['name']}: {r.get('error','')[:110]}" for r in permanent[:4])
        return Incident(
            "dependency_canary", "resource", "critical",
            f"{len(permanent)} dependency(ies) permanently broken",
            f"A model was retired, a key revoked, or an endpoint moved — these "
            f"do not self-heal and the calling code swallows the error, so the "
            f"feature is dead but looks healthy. {detail}",
            {"permanent": [r["name"] for r in permanent]},
        )

    if persistent:
        detail = "; ".join(
            f"{r['name']} (×{r.get('streak')}): {r.get('error','')[:90]}" for r in persistent[:4])
        return Incident(
            "dependency_canary", "resource", "high",
            f"{len(persistent)} dependency(ies) failing repeatedly",
            f"Not a blip — these have failed several consecutive canary runs. {detail}",
            {"persistent": [r["name"] for r in persistent]},
        )

    age = time.time() - float(st.get("ts") or 0)
    stale_after = scfg().get("canary_stale_s", 3 * 3600)
    if age > stale_after:
        return Incident(
            "dependency_canary", "resource", "medium",
            "Dependency canary has stopped running",
            f"Last run was {int(age / 60)} min ago. Until it resumes, a retired "
            f"model or revoked key would go unnoticed again.",
            {"age_seconds": int(age)},
        )
    return None


@check("silent_errors", "pipeline")
def _silent_errors() -> Optional[Incident]:
    """Watch the errors the code deliberately throws away.

    Distinct from `worker_task_failures`, which reads Celery's task_failure
    signal — that only fires on UNCAUGHT exceptions, so it is structurally
    blind to every `except: pass` in the codebase. Those are where a feature
    dies quietly: the ledger stops recording, the email stops sending, a
    retired model makes a call return nothing. app.services.silent_errors
    counts them; this decides when a count is worth waking someone for.

    Two signals, deliberately different severities:
      NEW fingerprint  -> medium. Something started failing that never failed
                          before. Almost always the interesting one — it is how
                          a retired model or a changed API surfaces.
      SPIKE            -> high. A known-and-tolerated failure has become a
                          flood, which usually means a dependency is down
                          rather than flaky.
    """
    from app.services.silent_errors import snapshot, SNAPSHOT_KEY, ALERTED_KEY

    rows = snapshot()
    if not rows:
        return None

    r = sentry_redis()
    try:
        previous = r.hgetall(SNAPSHOT_KEY) or {}
        alerted = set(r.smembers(ALERTED_KEY) or [])
    except Exception:
        return None

    new_rows, spiking = [], []
    spike_threshold = scfg().get("silent_spike", 50)

    for row in rows:
        fp = row["fingerprint"]
        if fp not in alerted:
            new_rows.append(row)
            continue
        try:
            delta = row["count"] - int(previous.get(fp, 0))
        except (TypeError, ValueError):
            delta = 0
        if delta >= spike_threshold:
            spiking.append((row, delta))

    # Record the counts we just saw, so the NEXT sweep measures a real delta
    # rather than re-reporting lifetime totals.
    try:
        if rows:
            r.hset(SNAPSHOT_KEY, mapping={x["fingerprint"]: x["count"] for x in rows})
            r.expire(SNAPSHOT_KEY, 14 * 24 * 3600)
    except Exception:
        pass

    if new_rows:
        # Mark as alerted BEFORE returning: a repeated incident for the same
        # fingerprint every 2 minutes is exactly the noise this project has
        # been digging itself out of.
        try:
            r.sadd(ALERTED_KEY, *[x["fingerprint"] for x in new_rows])
            r.expire(ALERTED_KEY, 14 * 24 * 3600)
        except Exception:
            pass
        top = new_rows[:5]
        detail = "; ".join(
            f"{x['site']} [{x['exc_type']}] ×{x['count']} — {x['sample'][:70]}"
            for x in top)
        return Incident(
            "silent_errors", "pipeline", "medium",
            f"{len(new_rows)} error(s) being swallowed silently",
            f"Code paths that catch-and-ignore have started failing: {detail}"
            + (f" (+{len(new_rows) - 5} more)" if len(new_rows) > 5 else ""),
            {"new": [x["fingerprint"] for x in new_rows[:20]]},
        )

    if spiking:
        row, delta = max(spiking, key=lambda t: t[1])
        return Incident(
            "silent_errors", "pipeline", "high",
            "A swallowed error is spiking",
            f"{row['site']} [{row['exc_type']}] rose by {delta} since the last "
            f"sweep (total {row['count']}). Sample: {row['sample'][:100]}",
            {"site": row["site"], "delta": delta, "total": row["count"]},
        )

    return None


@check("payment_reconciliation", "business")
def _payment_reconciliation() -> Optional[Incident]:
    """Watch the safety net that watches the money.

    Deliberately distinct from `payment_failures` above, which counts rows in
    OUR table with status='failed'. The failure this one catches leaves NO row
    — a payment Dodo settled whose webhook never arrived — so it is invisible
    to any query over our own data. The hourly reconcile task writes its result
    to Redis and this reads it.

    Two things warrant an alert:
      1. It HEALED something -> a customer's payment really did go missing.
         Critical: the money path is unreliable and you want to know today.
      2. It has not run in a while -> the safety net is off and you would not
         otherwise notice, because a job that is not running raises nothing.
    """
    import json
    from app.services.payment_reconciliation_service import REDIS_STATE_KEY

    try:
        raw = sentry_redis().get(REDIS_STATE_KEY)
    except Exception:
        return None  # Redis itself is covered by redis_reachable

    if not raw:
        return None  # never run yet (fresh deploy) — staleness needs a baseline

    try:
        st = json.loads(raw)
    except (TypeError, ValueError):
        return None

    healed = int(st.get("healed_total") or 0)
    if healed:
        return Incident(
            "payment_reconciliation", "business", "critical",
            "Payments were missing and had to be repaired",
            f"The reconciler healed {healed} payment(s)/subscription(s) Dodo had "
            f"but we did not. Webhook delivery is dropping events — check the "
            f"endpoint and Dodo's delivery log.",
            {"healed": healed, "detail": st},
        )

    if st.get("errored"):
        return Incident(
            "payment_reconciliation", "business", "high",
            "Payment reconciliation is erroring",
            "The reconcile pass reported errors, so missing payments may be "
            "going undetected.", {"detail": st},
        )

    age = time.time() - float(st.get("ts") or 0)
    stale_after = scfg().get("reconcile_stale_s", 3 * 3600)
    if age > stale_after:
        return Incident(
            "payment_reconciliation", "business", "high",
            "Payment reconciliation has stopped running",
            f"Last successful pass was {int(age / 60)} min ago (expected hourly). "
            f"Until it resumes, a payment whose webhook is lost will go unnoticed.",
            {"age_seconds": int(age)},
        )
    return None


@check("upload_abuse", "business")
def _upload_abuse() -> Optional[Incident]:
    r = sentry_redis()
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


# ── dependency ────────────────────────────────────────────
@check("residential_proxy_down", "infra")
def _residential_proxy_down() -> Optional[Incident]:
    """The YouTube residential proxy (home reverse-tunnel behind YTDLP_PROXY) is
    what lets URL downloads dodge YouTube's datacenter-IP 403. If it's unreachable,
    every no-captions URL transcription fails with a user-facing "system issue".
    A dropped tunnel is invisible otherwise — catch it here so it pages instead.
    """
    import os
    import socket
    from urllib.parse import urlparse
    from app.config import settings

    if not settings.URL_TRANSCRIPTION_ENABLED:
        return None
    proxy = os.getenv("YTDLP_PROXY", "").strip()
    if not proxy:
        return None
    parsed = urlparse(proxy)
    host, port = parsed.hostname, (parsed.port or 8890)
    if not host:
        return None
    try:
        with socket.create_connection((host, port), timeout=5):
            return None  # tunnel is up
    except OSError as e:
        if _deploy_in_progress():
            return None
        return Incident("residential_proxy_down", "infra", "high",
                        "YouTube residential proxy down",
                        f"Can't reach the YTDLP proxy at {host}:{port} ({e}). URL "
                        f"transcriptions without manual captions will fail with a "
                        f"'system issue' until the home reverse-tunnel is restored.",
                        {"host": host, "port": port})


# ── error firehose ────────────────────────────────────────
_ERRORS_KEY = "hermes:errors"
_ERRORS_CURSOR = "hermes:errors_cursor"


@check("worker_task_failures", "pipeline")
def _worker_task_failures() -> Optional[Incident]:
    """Hermes's "know every error" firehose → Telegram.

    The Celery task_failure signal (app.celery_app) records every uncaught task
    crash to a capped Redis list. Each sweep we drain what's NEW since the last
    cursor and self-deliver ONE batched Telegram (grouped by task + exception),
    then advance the cursor. Returns None so the standard cooldown/dedup path
    can't suppress or drop errors — every failure is reported exactly once.
    """
    from hermes.sentry import alerting

    r = sentry_redis()
    try:
        cursor = float(r.get(_ERRORS_CURSOR) or 0)
    except (TypeError, ValueError):
        cursor = 0.0

    new, newest = [], cursor
    for item in r.lrange(_ERRORS_KEY, 0, 199):  # newest first
        try:
            rec = json.loads(item)
        except (ValueError, TypeError):
            continue
        ts = float(rec.get("ts") or 0)
        if ts > cursor:
            new.append(rec)
            newest = max(newest, ts)

    if newest > cursor:
        r.set(_ERRORS_CURSOR, newest)
    if new:
        alerting.send_worker_errors(new)
    return None


@check("coaching_model_alive", "resource")
def _coaching_model_alive() -> Optional[Incident]:
    """Is the real-time coaching model still served?

    Exists because ministral-3:8b was retired on 2026-07-15 and nobody noticed
    for 13 days: coach_service swallows the error and returns None, so Interview,
    Sales and Discovery just stopped suggesting anything while still looking
    healthy from the outside. A model provider retiring something under us is
    routine; discovering it from a customer is not.

    Deliberately cheap — a 5-token generation, not a real prompt.
    """
    from app.services.codex_client import CodexClient, using_codex
    if using_codex():
        try:
            if CodexClient().status()["healthy"]:
                return None
        except Exception:
            pass
        return Incident(
            "coaching_model_alive", "resource", "critical",
            "Codex worker unavailable",
            "The active Codex worker cannot serve LLM jobs. Check its service, sign-in and plan allowance.",
            {"provider": "codex"},
        )
    try:
        from app.config import settings
        from app.services.ollama_key_pool import get_ollama_key_pool

        model = settings.OLLAMA_INTERVIEW_MODEL
        client = get_ollama_key_pool().get_client(max_wait=10.0)
        client.generate(model=model, prompt="ok", options={"num_predict": 5})
        return None
    except Exception as e:
        detail = str(e)
        # A retirement or an unknown model is permanent and silently breaks a
        # paid feature; a 429 or a timeout is transient and self-heals.
        permanent = any(t in detail.lower() for t in ("retired", "not found", "does not exist", "unknown model"))
        if not permanent:
            return None
        return Incident(
            "coaching_model_alive", "resource", "critical",
            "Coaching model unavailable",
            f"OLLAMA_INTERVIEW_MODEL={model} cannot be used: {detail[:200]}. "
            f"Interview/Sales/Discovery suggestions are silently returning nothing.",
            {"model": model},
        )


@check("pending_bookings_stuck", "pipeline")
def _pending_bookings_stuck() -> Optional[Incident]:
    """Somebody was promised an appointment we could not deliver.

    When Cal.com is unreachable a booking is HELD and the caller is told their
    confirmation is coming. Almost always it lands minutes later. When it does
    not — the slot was taken directly in Cal.com meanwhile, the owner
    disconnected their calendar, the outage outlasted the retries — the only
    thing that can put it right is a person with a phone.

    So this is high severity and names the caller. It is the one failure in the
    system where a real member of the public is expecting something to happen.
    """
    try:
        from app.services import pending_bookings as pb
        failed = pb.needing_a_human()
        waiting = pb.due(limit=50)
    except Exception:
        return None

    if failed:
        who = "; ".join(
            f"{r.get('attendee_name')} ({r.get('attendee_phone') or r.get('attendee_email') or 'no contact'}) "
            f"for {str(r.get('start_at'))[:16]}"
            for r in failed[:4])
        return Incident(
            "pending_bookings_stuck", "pipeline", "high",
            f"{len(failed)} booking(s) promised but never made",
            f"These people were told their appointment was reserved and the "
            f"confirmation was coming. It never did, and it will not without "
            f"someone calling them. {who}",
            {"failed": len(failed)},
        )

    # Still retrying, but long enough that the outage is not brief any more.
    stale = [r for r in waiting if int(r.get("attempts") or 0) >= 3]
    if stale:
        return Incident(
            "pending_bookings_stuck", "pipeline", "medium",
            f"{len(stale)} booking(s) waiting on the calendar provider",
            f"Held while Cal.com was unreachable and still not delivered after "
            f"several attempts. Nobody has been let down yet — they were told "
            f"the confirmation would follow — but this is no longer a blip.",
            {"waiting": len(stale)},
        )
    return None


@check("calcom_slow", "resource")
def _calcom_slow() -> Optional[Incident]:
    """Is the booking provider timing out on people?

    Cal.com normally answers in well under a second (measured: 0.89s median,
    3.9s worst of 14). A run of timeouts means it is degrading, and the only
    previous signal was a customer saying booking had stopped working.

    Reads now fall back to a cached answer, so a few timeouts are absorbed and
    nobody notices — which is exactly why this needs to be visible. Silent
    degradation still ends in a booking failure once the cache is cold.
    """
    import time as _t
    try:
        r = sentry_redis()
        hour = int(_t.time() // 3600)
        now = int(r.get(f"calcom:timeouts:{hour}") or 0)
        prev = int(r.get(f"calcom:timeouts:{hour - 1}") or 0)
    except Exception:
        return None

    recent = now + prev
    threshold = scfg().get("calcom_timeout_threshold", 8)
    if recent < threshold:
        return None
    return Incident(
        "calcom_slow", "resource", "medium",
        f"Cal.com timed out {recent} times in the last hour",
        f"The booking provider is answering slowly. Availability reads fall back "
        f"to a cached answer so most callers will not notice yet, but a booking "
        f"still needs a live write — expect failures if this continues. Normal is "
        f"under a second.",
        {"timeouts": recent},
    )


_BOOKING_PROBE_KEY = "sentry:booking_connections"
_BOOKING_PROBE_EVERY_S = 15 * 60
# Bounded so a future with hundreds of customers cannot turn one sweep into
# hundreds of outbound calls.
_BOOKING_PROBE_MAX = 25


def _probe_booking_connections() -> dict:
    """Ask each connected calendar a real question and see if it answers.

    ONLY Cal.com is probed. A `webhook` connection points at a workflow the
    customer owns — n8n, Make, Zapier — and firing it every 15 minutes would
    run their automation for real. Silence is the correct behaviour there.
    """
    from datetime import datetime, timedelta, timezone as _tz

    from app.services.connection_service import get_connection
    from app.services.voice_tools.providers.calcom import CALCOM_BASE, DEFAULT_SLOTS_VERSION

    broken, checked = [], 0
    try:
        rows = (
            get_supabase_client().from_("user_connections")
            .select("user_id").eq("provider", "calcom").eq("status", "active")
            .limit(_BOOKING_PROBE_MAX).execute()
        ).data or []
    except Exception as e:
        logger.warning(f"booking probe could not list connections: {e}")
        return {"ts": time.time(), "broken": [], "checked": 0}

    start = datetime.now(_tz.utc) + timedelta(days=1)
    for row in rows:
        user_id = row.get("user_id")
        conn = get_connection(user_id, "calcom")
        if not conn:
            continue
        config = conn.get("config") or {}
        api_key = (conn.get("secrets") or {}).get("api_key")
        event_type_id = config.get("event_type_id")
        if not api_key or not event_type_id:
            continue
        checked += 1
        try:
            response = httpx.get(
                f"{CALCOM_BASE}/slots",
                params={
                    "eventTypeId": str(event_type_id),
                    "start": start.strftime("%Y-%m-%dT00:00:00Z"),
                    "end": (start + timedelta(days=1)).strftime("%Y-%m-%dT00:00:00Z"),
                },
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "cal-api-version": config.get("slots_api_version") or DEFAULT_SLOTS_VERSION,
                },
                timeout=15.0,
            )
        except Exception:
            continue  # transient: a blip must not page anyone

        # 404 = the event type is gone (deleted, or recreated with a new id).
        # 401/403 = the key was revoked or rotated. Neither self-heals, and
        # both are invisible until a visitor is told the calendar can't be
        # checked — which is how 2193571 stayed broken.
        if response.status_code == 404:
            broken.append({"user_id": user_id, "event_type_id": event_type_id,
                           "why": f"event type {event_type_id} no longer exists"})
        elif response.status_code in (401, 403):
            broken.append({"user_id": user_id, "event_type_id": event_type_id,
                           "why": "Cal.com rejected the API key"})

    return {"ts": time.time(), "broken": broken, "checked": checked}


@check("booking_connections", "resource")
def _booking_connections() -> Optional[Incident]:
    """Is anyone's connected calendar quietly dead?

    The connection row says `active` the moment the API KEY verified, and it
    never says anything else. A stale event type or a rotated key then fails
    every single lookup while the dashboard stays green — the assistant tells
    visitors it cannot check the calendar and the owner finds out only if
    someone bothers to complain.

    The probe is throttled and its verdict cached, so the alert persists
    between probes instead of flapping every sweep.
    """
    import json as _json

    r = sentry_redis()
    state = None
    try:
        raw = r.get(_BOOKING_PROBE_KEY)
        if raw:
            state = _json.loads(raw)
    except Exception:
        state = None

    if not state or time.time() - float(state.get("ts") or 0) > _BOOKING_PROBE_EVERY_S:
        state = _probe_booking_connections()
        try:
            r.set(_BOOKING_PROBE_KEY, _json.dumps(state), ex=_BOOKING_PROBE_EVERY_S * 4)
        except Exception:
            pass

    broken = state.get("broken") or []
    if not broken:
        return None

    detail = "; ".join(f"{b['user_id'][:8]}: {b['why']}" for b in broken[:5])
    return Incident(
        "booking_connections", "resource", "high",
        f"{len(broken)} calendar connection(s) failing every lookup",
        f"These accounts show a healthy connection but cannot book anything — "
        f"the assistant is telling their visitors it can't check the calendar. "
        f"This does not self-heal; the owner has to pick the right event type "
        f"or paste a new key. {detail}",
        {"broken": len(broken), "checked": state.get("checked", 0)},
    )


# ── who watches the watchman ──────────────────────────────
@check("external_heartbeat", "infra")
def _external_heartbeat() -> Optional[Incident]:
    """Is anything OUTSIDE this machine still expecting to hear from Hermes?

    Hermes watches the platform; heartbeat.py proves Hermes is alive. But that
    proof only helps if something off this box is waiting for it, because a
    watcher sharing a host with the thing it watches dies with it.

    That job belonged to a GitHub Actions cron. On 2026-08-06 the repo's Actions
    minutes ran out, and every workflow — CI, deploy, and the watchdog — started
    failing two seconds in, before a single step ran. No step, no alert. The
    dead-man's switch had been dead for over a day and the only evidence was a
    red tick on a page nobody has open.

    So the switch moved to an outbound ping, and THIS is what stops the same
    thing happening again: a ping that is failing, or a HERMES_HEARTBEAT_URL
    that was never set, is now an incident. It fires while Hermes is alive —
    which is exactly when there is still somebody able to fix it. Once he is
    gone this check goes with him, and that is fine: by then the external
    watchdog is the one raising the alarm.

    Not critical. Nothing is down; the platform is fine and Hermes is plainly
    running or this code would not be executing. What is missing is the ability
    to find out when he STOPS, and that deserves a nag, not a siren.
    """
    from hermes.sentry.heartbeat import ping_status

    st = ping_status()
    result = st.get("result")

    if result in ("ok", "never", "unknown"):
        # "never" is a process that has not finished its first sweep; "unknown"
        # is Redis being unreadable, which _redis_reachable already reports.
        return None

    if result == "unconfigured":
        return Incident(
            "external_heartbeat", "infra", "medium",
            "Nothing outside this machine is watching Hermes",
            "HERMES_HEARTBEAT_URL is not set, so Hermes is not pinging any "
            "external watchdog. If he stops — container killed, Redis gone, "
            "model retired — the alerts simply end, and silence looks exactly "
            "like a healthy platform. Create a free check at healthchecks.io "
            "(or Cronitor / Better Stack), put its ping URL in .env as "
            "HERMES_HEARTBEAT_URL, and restart. Takes about two minutes.",
            {"configured": 0},
        )

    return Incident(
        "external_heartbeat", "infra", "medium",
        "Hermes cannot reach his external watchdog",
        f"The outbound heartbeat ping is failing ({result}), so the watchdog "
        f"will soon report Hermes as dead even though he is running — and, "
        f"worse, a REAL death would now be indistinguishable from this. Check "
        f"HERMES_HEARTBEAT_URL is still valid and that the container has "
        f"outbound network.",
        {"configured": 1, "last_result": result,
         "age_seconds": st.get("age_seconds")},
    )
