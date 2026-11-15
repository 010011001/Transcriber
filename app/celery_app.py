"""Celery application factory.

This module creates and configures the Celery application instance.
The app is configured to use Redis as the message broker and result backend.

Queue sizing:
- Max concurrent: 32 (8 workers × threads pool, concurrency 4)
- Queue buffer: 50 additional jobs (82 total)
- Hard reject with 503: when total jobs exceed MAX_QUEUE_SIZE
- Stale task timeout: 15 minutes (for slow Ollama)

Pool note: workers use the `threads` pool (I/O-bound: each task waits on Groq
Whisper + Ollama cloud). One process per worker means a single shared
GroqKeyPool/OllamaKeyPool per container, so the per-key rate limiting is
coordinated across the 4 threads. Trade-off: Celery's HARD task_time_limit is
not enforced with the threads pool (only the soft limit fires) — tasks rely on
their own internal timeouts (Ollama 600s, Groq httpx timeouts).

Usage:
    # Start a worker:
    celery -A app.celery_app worker --loglevel=info --hostname=worker-1

    # Submit a task:
    from app.worker.tasks import process_file_transcription, process_url_transcription

    task = process_file_transcription.delay(
        task_id="uuid",
        file_path="/path/to/file.wav",
        source_name="optional_name",
        client_ip="127.0.0.1"
    )
"""

import os
import logging
from celery import Celery
from celery.schedules import crontab

logger = logging.getLogger(__name__)

# Queue size limits
MAX_CONCURRENT_TASKS = 32   # 8 workers × threads pool concurrency 4
QUEUE_BUFFER_SIZE = 50      # Additional jobs that can wait (increased for stress testing)
MAX_QUEUE_SIZE = MAX_CONCURRENT_TASKS + QUEUE_BUFFER_SIZE  # 32 + 50 = 82 total
STALE_TASK_TIMEOUT_SECONDS = 15 * 60  # 15 minutes

# Create Celery application
celery_app = Celery("transcriber")

# Configure Celery from environment
celery_app.conf.update(
    broker_url=os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:6379/0"),
    result_backend=os.getenv("CELERY_RESULT_BACKEND", "redis://127.0.0.1:6379/0"),
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=3600,  # 1 hour max per task
    task_soft_time_limit=3300,  # 55 minutes soft limit
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # Queue size limits — prevent broker memory exhaustion
    worker_pool_puts=QUEUE_BUFFER_SIZE,
    broker_transport_options={
        "queue_max_priority": 10,
        "priority_levels": 10,
    },
    task_queue_max_priority=10,
    task_default_priority=1,
    # Route Hermes bug-report analysis to its own isolated queue. The 8
    # transcription workers consume the default queue only (no -Q), so they
    # never touch `hermes`, and the dedicated hermes-worker consumes only it.
    task_routes={
        "app.worker.tasks.analyze_bug_report": {"queue": "hermes"},
        "app.worker.tasks.hermes_sentry_sweep": {"queue": "hermes"},
        "app.worker.tasks.hermes_sentry_digest": {"queue": "hermes"},
    },
)

# Auto-discover tasks in app.worker module
celery_app.autodiscover_tasks(["app.worker"])


# ─── Hermes error firehose ──────────────────────────────────────────────────
# Record every uncaught task failure to a capped Redis list so the Hermes sentry
# sweep can batch new ones to Telegram (see hermes/sentry/checks._worker_task_failures).
# Connected in every worker process (this module is the Celery entrypoint).
# Fail-open and dependency-free: monitoring must never break a worker.
from celery.signals import task_failure


@task_failure.connect
def _hermes_record_task_failure(sender=None, task_id=None, exception=None, einfo=None, **_):
    try:
        import json
        import time as _time
        import redis as _redis
        client = _redis.from_url(os.getenv("CELERY_BROKER_URL", "redis://127.0.0.1:6379/0"))
        rec = json.dumps({
            "ts": _time.time(),
            "task": getattr(sender, "name", str(sender)),
            "task_id": task_id,
            "exc_type": type(exception).__name__ if exception is not None else "Unknown",
            "exc": str(exception)[:300],
        })
        client.lpush("hermes:errors", rec)
        client.ltrim("hermes:errors", 0, 199)
        client.expire("hermes:errors", 86400)
    except Exception:
        pass

# Periodic task schedule (requires celery beat running alongside workers)
celery_app.conf.beat_schedule = {
    'recover-knowledge-imports': {'task':'app.worker.tasks.recover_knowledge_imports','schedule':60.0},
    # Hermes sentry: proactive health sweep (every 2 min) + low/medium digest (hourly).
    "hermes-sentry-sweep": {
        "task": "app.worker.tasks.hermes_sentry_sweep",
        "schedule": 120.0,
    },
    "hermes-sentry-digest": {
        "task": "app.worker.tasks.hermes_sentry_digest",
        "schedule": 3600.0,
    },
    # Every 10 min: write off uploads abandoned mid-transfer. Cheap (a Redis
    # scan), and the threshold itself is 2h, so the interval only decides how
    # promptly the user sees "upload didn't finish" rather than a dead spinner.
    # Every minute: deliver bookings held while Cal.com was unreachable. Fast
    # BECAUSE a real person was told their slot is reserved and the
    # confirmation is coming — the gap between the provider recovering and that
    # promise being kept is the whole cost here. Cheap when the queue is empty,
    # which is nearly always.
    "flush-pending-bookings": {
        "task": "app.worker.tasks.flush_pending_bookings",
        "schedule": 60.0,
    },
    "sweep-stranded-uploads": {
        "task": "app.worker.tasks.sweep_stranded_uploads",
        "schedule": 600.0,
    },
    # Every 30 min: call every external dependency for real. Not more often —
    # these are live API calls, and the failures it catches (a retired model, a
    # revoked key) are permanent, so finding them within half an hour is plenty.
    "dependency-canary": {
        "task": "app.worker.tasks.run_dependency_canary",
        "schedule": 1800.0,
    },
    # Hourly: diff Dodo against our payments/profiles and heal anything the
    # webhooks never delivered. Hourly (not per-minute) because Dodo's own
    # retries cover the short window — this only catches the outage that
    # outlasted them, and the Hermes check below notices if it stops running.
    "reconcile-dodo-payments": {
        "task": "app.worker.tasks.reconcile_dodo_payments",
        "schedule": 3600.0,
    },
    # Daily 04:00 UTC: expire subscriptions whose renewal date is more than the
    # grace period past due. 04:00 sits after the 03:15 database backup and before
    # the 06:00 tips job, so a downgrade is always captured by the NEXT backup
    # rather than landing mid-dump. Daily (not hourly) because the rule itself is
    # measured in days — running it more often would only shift the downgrade by
    # hours while multiplying reads of the whole profiles table.
    "expire-lapsed-subscriptions": {
        "task": "app.worker.tasks.expire_lapsed_subscriptions",
        "schedule": crontab(hour=4, minute=0),
    },
    # Daily 06:00 UTC: refresh coaching technique tips from curated public URLs.
    "refresh-coaching-tips": {
        "task": "app.worker.tasks.refresh_coaching_tips",
        "schedule": crontab(hour=6, minute=0),
    },
    # Every 60s: finalize live sessions that dropped and were never resumed
    # (grace window) so their transcript is saved instead of expiring from Redis.
    "sweep-stale-live-sessions": {
        "task": "app.worker.tasks.sweep_stale_live_sessions",
        "schedule": 60.0,
    },
    # Every 60s: auto-end abandoned public-API Voice AI sessions (idle past
    # grace) so they are billed + saved instead of lingering/expiring.
    "sweep-stale-voice-api-sessions": {
        "task": "app.worker.tasks.sweep_stale_voice_api_sessions",
        "schedule": 60.0,
    },
    # Every 5 min: close support-widget conversations abandoned past the idle
    # grace window. Slower than the session sweeps above because nothing is
    # billed here (the credit is taken on the first reply) — this only decides
    # whether an opted-in conversation gets persisted before its Redis keys go.
    "sweep-stale-widget-sessions": {
        "task": "app.worker.tasks.sweep_stale_widget_sessions",
        "schedule": 300.0,
    },
    # Same idea for in-app text chats: people close the tab rather than
    # clicking End, and the transcript only lands when the session finalises.
    # Facebook Messenger threads. Same reasoning as the widget sweep: nothing
    # is billed here, this only decides whether an opted-in conversation is
    # written down before its Redis keys expire.
    "sweep-stale-messenger-threads": {
        "task": "app.worker.tasks.sweep_stale_messenger_threads",
        "schedule": 300.0,
    },
    "sweep-stale-chat-sessions": {
        "task": "app.worker.tasks.sweep_stale_chat_sessions",
        "schedule": 300.0,
    },
}


@celery_app.task(bind=True, name="app.celery_app.health_check")
def health_check(self):
    """Simple health check task to verify worker is responsive."""
    return {
        "status": "healthy",
        "worker": self.request.hostname,
    }
