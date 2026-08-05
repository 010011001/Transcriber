"""Sentry thresholds: defaults merged with hermes/config.yaml `sentry:` block."""
from hermes.config import load_config

_DEFAULTS = {
    "sweep_interval_sec": 120, "digest_interval_sec": 3600, "cooldown_sec": 1800,
    "stuck_pending_sec": 900, "failed_spike": 10, "min_workers": 8,
    "payment_fails": 3, "abuse_tasks": 50, "recall_count": 3, "enabled": True,
    # The reconciler runs hourly; 3h allows two consecutive misses (a deploy,
    # a slow Dodo call) before crying wolf, while still catching a beat that
    # has genuinely stopped.
    "reconcile_stale_s": 3 * 3600,
    # Growth in a single swallowed-error fingerprint, within one sweep (120s),
    # that turns a tolerated failure into a page. A handful is normal; 50 in two
    # minutes means a dependency is down rather than flaky.
    "silent_spike": 50,
    # Consecutive canary failures before a TRANSIENT provider error pages. The
    # canary runs every 30 min, so 3 means "down for roughly an hour" — long
    # enough that a 429 or a blip has cleared, short enough to matter.
    # (Permanent failures — retired model, revoked key — page on the first run,
    # because they never clear.)
    "canary_streak": 3,
    "canary_stale_s": 3 * 3600,
    # Abandoned uploads tolerated before it reads as the upload path breaking
    # rather than people closing tabs.
    "abandoned_uploads": 3,
}


def scfg() -> dict:
    cfg = dict(_DEFAULTS)
    cfg.update(load_config().sentry or {})
    return cfg
