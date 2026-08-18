"""Thread-safe Groq API key pool with round-robin rotation, rate limiting, and 429 cooldown.

Each key tracks per-minute and per-day request counts against Groq's limits
(20 RPM, 2000 RPD). On a 429 response, the key enters a 60-second cooldown
and the pool immediately fails over to the next available key.
"""
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional

import httpx

from app.config import settings
from app.services import rate_budget

logger = logging.getLogger(__name__)

GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"


@dataclass
class KeyState:
    """Per-key tracking state."""
    key: str
    label: str  # e.g. "key_1", "key_legacy"
    requests_this_minute: int = 0
    requests_today: int = 0
    total_lifetime_requests: int = 0
    requests_this_week: int = 0
    requests_this_month: int = 0
    requests_last_month: int = 0
    is_cooling: bool = False
    cooldown_until: float = 0.0
    minute_window_start: float = field(default_factory=time.time)
    day_start: str = field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    week_start: str = field(default_factory=lambda: datetime.now(timezone.utc).strftime("%G-W%V"))
    month_start: str = field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m"))
    # Health / ban status
    banned: bool = False
    ban_reason: str = ""
    last_health_check: float = 0.0


class GroqKeyPool:
    """Thread-safe round-robin pool of Groq API keys with rate limiting."""

    _instance: Optional["GroqKeyPool"] = None
    _instance_lock = threading.Lock()

    def __new__(cls) -> "GroqKeyPool":
        """Singleton — one pool per process (safe for Celery fork workers)."""
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._lock = threading.Lock()
        self._keys: List[KeyState] = []
        self._index = 0
        self._load_keys()
        self._initialized = True

    def _load_keys(self):
        """Load GROQ_API_KEY_1..16 from env, falling back to legacy GROQ_API_KEY."""
        seen = set()

        for i in range(1, 17):
            key = os.getenv(f"GROQ_API_KEY_{i}", "").strip()
            if key and key not in seen:
                self._keys.append(KeyState(key=key, label=f"key_{i}"))
                seen.add(key)

        # Legacy fallback
        legacy = os.getenv("GROQ_API_KEY", "").strip()
        if legacy and legacy not in seen:
            self._keys.append(KeyState(key=legacy, label="key_legacy"))
            seen.add(legacy)

        logger.info(f"GroqKeyPool loaded {len(self._keys)} unique API keys")

    # --------------------------------------------------------------------- #
    #  Public API                                                            #
    # --------------------------------------------------------------------- #

    def acquire_key(self, max_wait: float = 120.0) -> str:
        """Get the next available API key, waiting if all are cooling.

        Args:
            max_wait: Maximum seconds to wait for a key to become available.

        Returns:
            A Groq API key string.

        Raises:
            RuntimeError: If no keys are configured or all keys exhausted after waiting.
        """
        if not self._keys:
            raise RuntimeError("No Groq API keys configured")

        deadline = time.time() + max_wait

        while True:
            chosen_key = None
            chosen_label = None
            with self._lock:
                now = time.time()

                # Try every key starting from current index
                for _ in range(len(self._keys)):
                    ks = self._keys[self._index % len(self._keys)]
                    self._index += 1

                    self._maybe_reset_windows(ks, now)

                    if ks.banned:
                        continue
                    if ks.is_cooling and now >= ks.cooldown_until:
                        ks.is_cooling = False
                        logger.info(f"[GroqPool] {ks.label} cooldown expired, back in rotation")

                    if ks.is_cooling:
                        continue

                    # Cooled by ANOTHER process? (None = Redis down, ignore.)
                    if rate_budget.is_cooling(self._budget_base(ks.label)) is True:
                        continue

                    # Shared budget is the real gate. None => Redis unavailable,
                    # so fall back to this process's in-memory counters, which
                    # is the pre-2026-08-18 behaviour.
                    claimed = rate_budget.claim(
                        self._budget_base(ks.label),
                        rate_budget.minute_and_day_windows(
                            settings.GROQ_RPM_LIMIT, settings.GROQ_RPD_LIMIT
                        ),
                    )
                    if claimed is False:
                        continue
                    if claimed is None:
                        if ks.requests_this_minute >= settings.GROQ_RPM_LIMIT:
                            continue
                        if ks.requests_today >= settings.GROQ_RPD_LIMIT:
                            continue

                    # Good to use — bump per-process gauges (fallback + display)
                    ks.requests_this_minute += 1
                    ks.requests_today += 1
                    ks.requests_this_week += 1
                    ks.requests_this_month += 1
                    ks.total_lifetime_requests += 1
                    chosen_key = ks.key
                    chosen_label = ks.label
                    break

            if chosen_key is not None:
                # Cross-process usage tally (the admin panel reads this) —
                # recorded OUTSIDE the lock so Redis latency can't block acquires.
                self._record_usage(chosen_label)
                return chosen_key

            # All keys busy — wait and retry
            if time.time() >= deadline:
                raise RuntimeError("All Groq API keys are rate-limited or cooling. Try again later.")

            time.sleep(1.0)

    def has_capacity(self) -> bool:
        """Is any key usable RIGHT NOW? Non-blocking, acquires nothing.

        Lets an interactive caller distinguish "we are saturated" from "the
        provider errored", so a visitor can be told to try again shortly rather
        than shown a generic failure. A question, not a request — it consumes
        no slot and never waits.
        """
        now = time.time()
        with self._lock:
            for ks in self._keys:
                if ks.banned:
                    continue
                if ks.is_cooling and now < ks.cooldown_until:
                    continue
                if ks.requests_this_minute >= settings.GROQ_RPM_LIMIT:
                    continue
                if ks.requests_today >= settings.GROQ_RPD_LIMIT:
                    continue
                return True
        return False

    def report_429(self, api_key: str, cooldown_seconds: float = 60.0):
        """Mark a key as cooling after a 429 response."""
        with self._lock:
            for ks in self._keys:
                if ks.key == api_key:
                    ks.is_cooling = True
                    ks.cooldown_until = time.time() + cooldown_seconds
                    # Publish the cooldown so the other 11 processes stop
                    # dialling this key too, instead of each rediscovering
                    # the 429 for itself.
                    rate_budget.set_cooldown(self._budget_base(ks.label), cooldown_seconds)
                    logger.warning(
                        f"[GroqPool] {ks.label} hit 429 — cooling for {cooldown_seconds}s "
                        f"(until {datetime.fromtimestamp(ks.cooldown_until, tz=timezone.utc).isoformat()})"
                    )
                    break

    def check_key_health(self, ks: KeyState) -> Dict:
        """Probe a single key against the Groq API to check if it's valid/banned.

        Returns a dict with 'status', 'banned', 'ban_reason'.
        """
        try:
            resp = httpx.get(
                GROQ_MODELS_URL,
                headers={"Authorization": f"Bearer {ks.key}"},
                timeout=10,
            )
            ks.last_health_check = time.time()

            if resp.status_code == 200:
                ks.banned = False
                ks.ban_reason = ""
                return {"status": "healthy", "banned": False, "ban_reason": ""}
            elif resp.status_code in (401, 403):
                detail = ""
                try:
                    body = resp.json()
                    detail = body.get("error", {}).get("message", resp.text[:200])
                except Exception:
                    detail = resp.text[:200]
                ks.banned = True
                ks.ban_reason = detail
                return {"status": "banned", "banned": True, "ban_reason": detail}
            elif resp.status_code == 429:
                ks.banned = False
                ks.ban_reason = ""
                return {"status": "rate_limited", "banned": False, "ban_reason": ""}
            else:
                return {"status": f"error_{resp.status_code}", "banned": False, "ban_reason": ""}
        except Exception as e:
            logger.error(f"[GroqPool] Health check failed for {ks.label}: {e}")
            return {"status": "error", "banned": False, "ban_reason": str(e)}

    def check_all_keys_health(self) -> List[Dict]:
        """Run health checks on all keys. Returns list of per-key results."""
        results = []
        for ks in self._keys:
            result = self.check_key_health(ks)
            result["label"] = ks.label
            results.append(result)
        return results

    def get_pool_status(self) -> Dict:
        """Return pool status for the monitoring endpoint."""
        with self._lock:
            now = time.time()
            total = len(self._keys)
            cooling = 0
            banned_count = 0
            keys_detail = []
            total_today = total_weekly = total_monthly = total_last_month = 0

            for ks in self._keys:
                self._maybe_reset_windows(ks, now)
                key_is_cooling = False
                if ks.is_cooling and now < ks.cooldown_until:
                    cooling += 1
                    key_is_cooling = True
                elif ks.is_cooling:
                    ks.is_cooling = False

                if ks.banned:
                    banned_count += 1

                # Cross-process usage (Redis) so the admin panel reflects worker
                # traffic too, not just this process. Falls back to in-memory.
                usage = self._read_usage(ks.label) or {
                    "requests_today": ks.requests_today,
                    "requests_this_week": ks.requests_this_week,
                    "requests_this_month": ks.requests_this_month,
                    "requests_last_month": ks.requests_last_month,
                    "total_lifetime_requests": ks.total_lifetime_requests,
                }
                total_today += usage["requests_today"]
                total_weekly += usage["requests_this_week"]
                total_monthly += usage["requests_this_month"]
                total_last_month += usage["requests_last_month"]

                keys_detail.append({
                    "label": ks.label,
                    "requests_this_minute": ks.requests_this_minute,
                    "requests_today": usage["requests_today"],
                    "requests_this_week": usage["requests_this_week"],
                    "requests_this_month": usage["requests_this_month"],
                    "requests_last_month": usage["requests_last_month"],
                    "total_lifetime_requests": usage["total_lifetime_requests"],
                    "is_cooling": key_is_cooling,
                    "cooldown_until": ks.cooldown_until if key_is_cooling else 0,
                    "banned": ks.banned,
                    "ban_reason": ks.ban_reason,
                    "last_health_check": ks.last_health_check,
                })

            return {
                "total_keys": total,
                "available_keys": total - cooling - banned_count,
                "cooling_keys": cooling,
                "banned_keys": banned_count,
                "total_today_requests": total_today,
                "total_weekly_requests": total_weekly,
                "total_monthly_requests": total_monthly,
                "total_last_month_requests": total_last_month,
                "keys": keys_detail,
            }

    # --------------------------------------------------------------------- #
    #  Internal                                                              #
    # --------------------------------------------------------------------- #

    def _maybe_reset_windows(self, ks: KeyState, now: float):
        """Reset minute, day, week, and month counters if their windows have elapsed."""
        # Reset per-minute counter
        if now - ks.minute_window_start >= 60:
            ks.requests_this_minute = 0
            ks.minute_window_start = now

        # Reset per-day counter
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if ks.day_start != today:
            ks.requests_today = 0
            ks.day_start = today

        # Reset per-week counter
        current_week = datetime.now(timezone.utc).strftime("%G-W%V")
        if getattr(ks, 'week_start', '') != current_week:
            ks.requests_this_week = 0
            ks.week_start = current_week

        # Reset per-month counter
        current_month = datetime.now(timezone.utc).strftime("%Y-%m")
        if getattr(ks, 'month_start', '') != current_month:
            ks.requests_last_month = ks.requests_this_month
            ks.requests_this_month = 0
            ks.month_start = current_month

    # --------------------------------------------------------------------- #
    #  Cross-process usage counters (Redis)                                  #
    #                                                                        #
    #  The in-memory counters above live per PROCESS, so the admin panel     #
    #  (web process) never saw transcription traffic (Celery worker process).#
    #  These Redis counters are written by every process that uses a key and #
    #  read by get_pool_status(), so the panel reflects real global usage.   #
    #  Best-effort: any Redis error is swallowed and we fall back to memory. #
    # --------------------------------------------------------------------- #

    @staticmethod
    def _budget_base(label: str) -> str:
        """Redis namespace for this key's SHARED rate budget + cooldown.

        Separate from `groq:usage:*` on purpose: those are cumulative
        display counters for the admin panel and must never be decremented
        by a rolled-back claim.
        """
        return f"groq:budget:{label}"

    @staticmethod
    def _usage_periods(now: datetime):
        return (
            now.strftime("%Y-%m-%d"),   # day
            now.strftime("%G-W%V"),     # ISO week
            now.strftime("%Y-%m"),      # month
        )

    def _record_usage(self, label: str) -> None:
        """Increment the shared (cross-process) request counters for a key."""
        try:
            from app.services.redis_service import get_redis_client
            client = get_redis_client()
            day, week, month = self._usage_periods(datetime.now(timezone.utc))
            base = f"groq:usage:{label}"
            pipe = client.pipeline()
            pipe.incr(f"{base}:day:{day}"); pipe.expire(f"{base}:day:{day}", 3 * 86400)
            pipe.incr(f"{base}:week:{week}"); pipe.expire(f"{base}:week:{week}", 14 * 86400)
            pipe.incr(f"{base}:month:{month}"); pipe.expire(f"{base}:month:{month}", 70 * 86400)
            pipe.incr(f"{base}:lifetime")
            pipe.execute()
        except Exception:
            pass  # usage stats are best-effort — never block a request

    def _read_usage(self, label: str):
        """Read the shared counters for a key. Returns None on any Redis error
        so the caller falls back to this process's in-memory numbers."""
        try:
            from app.services.redis_service import get_redis_client
            client = get_redis_client()
            now = datetime.now(timezone.utc)
            day, week, month = self._usage_periods(now)
            last_month = (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
            base = f"groq:usage:{label}"
            vals = client.mget(
                f"{base}:day:{day}", f"{base}:week:{week}", f"{base}:month:{month}",
                f"{base}:month:{last_month}", f"{base}:lifetime",
            )

            def _to_int(v):
                if v is None:
                    return 0
                if isinstance(v, bytes):
                    v = v.decode("utf-8", "ignore")
                try:
                    return int(v)
                except (TypeError, ValueError):
                    return 0

            return {
                "requests_today": _to_int(vals[0]),
                "requests_this_week": _to_int(vals[1]),
                "requests_this_month": _to_int(vals[2]),
                "requests_last_month": _to_int(vals[3]),
                "total_lifetime_requests": _to_int(vals[4]),
            }
        except Exception:
            return None
