"""Sentry thresholds: defaults merged with hermes/config.yaml `sentry:` block."""
from hermes.config import load_config

_DEFAULTS = {
    "sweep_interval_sec": 120, "digest_interval_sec": 3600, "cooldown_sec": 1800,
    "stuck_pending_sec": 900, "failed_spike": 10, "min_workers": 8,
    "payment_fails": 3, "abuse_tasks": 50, "recall_count": 3, "enabled": True,
}


def scfg() -> dict:
    cfg = dict(_DEFAULTS)
    cfg.update(load_config().sentry or {})
    return cfg
