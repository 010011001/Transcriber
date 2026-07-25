"""Thread-safe AssemblyAI API key pool with least-loaded session distribution.

Unlike the Groq/Ollama pools (which throttle short request/response calls by
requests-per-minute), AssemblyAI live transcription opens a *long-lived
streaming WebSocket* per session. The binding constraint is therefore the
number of **concurrent streams** a key can hold, not RPM. So this pool tracks
`active_sessions` per key and hands out the least-loaded key, freeing the slot
again via `release_key()` when the session ends.

Keys are read from env as ASSEMBLYAI_KEY_1..10, falling back to the legacy
single ASSEMBLYAI_API_KEY. (Numbered keys are read directly here rather than in
config, matching GroqKeyPool / OllamaKeyPool.)
"""
import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from app.config import settings

logger = logging.getLogger(__name__)

# Number of numbered key slots to scan in env.
_MAX_KEY_SLOTS = 10
# How long a key cools off after an auth/limit failure before re-entering rotation.
_DEFAULT_COOLDOWN_SECONDS = 120.0


@dataclass
class KeyState:
    """Per-key concurrency tracking state."""
    key: str
    label: str  # e.g. "aai_key_1", "aai_key_legacy"
    active_sessions: int = 0
    total_lifetime_sessions: int = 0
    is_cooling: bool = False
    cooldown_until: float = 0.0  # epoch seconds


class AssemblyAIKeyPool:
    """Thread-safe pool that spreads live sessions across AssemblyAI keys (least-loaded)."""

    _instance: Optional["AssemblyAIKeyPool"] = None
    _instance_lock = threading.Lock()

    def __new__(cls) -> "AssemblyAIKeyPool":
        """Singleton — one pool per process."""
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
        # Proactive per-key stream cap — refuse a key already holding this many
        # live sessions instead of overshooting the provider limit and eating a
        # 120s cooldown. Default 5 = AssemblyAI free-tier concurrency.
        self._max_per_key = max(1, int(getattr(settings, "ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", 5)))
        self._load_keys()
        self._initialized = True

    def _load_keys(self):
        """Load ASSEMBLYAI_KEY_1..N from env, falling back to legacy ASSEMBLYAI_API_KEY."""
        seen = set()

        for i in range(1, _MAX_KEY_SLOTS + 1):
            key = os.getenv(f"ASSEMBLYAI_KEY_{i}", "").strip()
            if key and key not in seen:
                self._keys.append(KeyState(key=key, label=f"aai_key_{i}"))
                seen.add(key)

        # Legacy fallback — the original single-key setting.
        legacy = (settings.ASSEMBLYAI_API_KEY or "").strip()
        if legacy and legacy not in seen:
            self._keys.append(KeyState(key=legacy, label="aai_key_legacy"))
            seen.add(legacy)

        logger.info(f"AssemblyAIKeyPool loaded {len(self._keys)} unique API keys")

    # --------------------------------------------------------------------- #
    #  Public API                                                            #
    # --------------------------------------------------------------------- #

    def acquire_key(self) -> Tuple[str, str]:
        """Reserve the least-loaded key for a new live session.

        Returns:
            (api_key, label) — caller MUST call release_key(label) when the
            session ends (success, abort, or error).

        Raises:
            RuntimeError: If no keys are configured, or every key is cooling.
        """
        if not self._keys:
            raise RuntimeError("No AssemblyAI API keys configured")

        with self._lock:
            now = time.time()

            # Wake any keys whose cooldown has elapsed.
            available = []
            for ks in self._keys:
                if ks.is_cooling and now >= ks.cooldown_until:
                    ks.is_cooling = False
                    logger.info(f"[AAIPool] {ks.label} cooldown expired, back in rotation")
                # Eligible only if neither cooling NOR already at the per-key cap.
                if not ks.is_cooling and ks.active_sessions < self._max_per_key:
                    available.append(ks)

            if not available:
                raise RuntimeError(
                    "All AssemblyAI API keys are at capacity or cooling. Try again later."
                )

            # Least-loaded: fewest active sessions wins.
            chosen = min(available, key=lambda k: k.active_sessions)
            chosen.active_sessions += 1
            chosen.total_lifetime_sessions += 1
            logger.info(
                f"[AAIPool] {chosen.label} acquired "
                f"(active={chosen.active_sessions}, lifetime={chosen.total_lifetime_sessions})"
            )
            return chosen.key, chosen.label

    def release_key(self, label: str) -> None:
        """Release a session slot held under `label` (floor at 0)."""
        with self._lock:
            for ks in self._keys:
                if ks.label == label:
                    ks.active_sessions = max(0, ks.active_sessions - 1)
                    logger.info(
                        f"[AAIPool] {ks.label} released (active={ks.active_sessions})"
                    )
                    break

    def report_auth_failure(self, label: str, cooldown_seconds: float = _DEFAULT_COOLDOWN_SECONDS) -> None:
        """Cool a key off after an auth/limit failure so it drops out of rotation."""
        with self._lock:
            for ks in self._keys:
                if ks.label == label:
                    ks.is_cooling = True
                    ks.cooldown_until = time.time() + cooldown_seconds
                    logger.warning(
                        f"[AAIPool] {ks.label} auth/limit failure — cooling for {cooldown_seconds}s "
                        f"(until {datetime.fromtimestamp(ks.cooldown_until, tz=timezone.utc).isoformat()})"
                    )
                    break

    def key_count(self) -> int:
        """Number of configured keys (for diagnostics)."""
        return len(self._keys)


def get_assemblyai_key_pool() -> AssemblyAIKeyPool:
    """Return the process-wide singleton pool."""
    return AssemblyAIKeyPool()
