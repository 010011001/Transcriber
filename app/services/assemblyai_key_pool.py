"""Cross-process AssemblyAI API key pool with least-loaded session distribution.

Unlike the Groq/Ollama pools (which throttle short request/response calls by
requests-per-minute), AssemblyAI live transcription opens a *long-lived
streaming WebSocket* per session. The binding constraint is therefore the
number of **concurrent streams** a key can hold, not RPM.

WHY THIS IS REDIS-BACKED (2026-07-26)
-------------------------------------
This pool used to count `active_sessions` in a plain instance attribute. That
was wrong the moment the API started running multiple workers: docker-compose
runs `uvicorn --workers 4`, and a per-process singleton means FOUR independent
counters. Each worker believed it could put ASSEMBLYAI_MAX_CONCURRENT_PER_KEY
sessions on every key, so the real per-key ceiling was 4x the intended one.

It stayed invisible only because the *admission* gates upstream
(MAX_LIVE_SESSIONS + MAX_VOICE_SESSIONS, both counted in Redis) capped total
sessions low enough that keys never overshot. Raising those caps toward what
the keys nominally support would have made workers converge on the same
"least-loaded" key, overshoot the provider limit, and trip a 120s cooldown that
removes MAX_CONCURRENT_PER_KEY slots at once — pushing load onto the remaining
keys and cascading.

The shared cooldown matters just as much as the shared count: a key cooled by
worker 2 must be cooled for workers 1, 3 and 4 too, or three of them keep
hammering a key the fourth already knows is rate-limited.

DATA MODEL
----------
    aai:key:{label}:sessions   ZSET  member=lease_id, score=lease expiry (epoch)
    aai:key:{label}:cooldown   STR   present => key is cooling (TTL-bounded)

Sessions are ZSET members rather than a counter so a leaked slot self-heals:
every acquire purges members whose lease has expired (ZREMRANGEBYSCORE). A
crashed worker therefore returns its slots automatically instead of holding
them until someone notices.

ACQUIRE IS ATOMIC WITHOUT LUA
----------------------------
Claim-then-verify, inside a MULTI/EXEC pipeline: ZADD the lease, read ZCARD,
and back out with ZREM if the count came back over the cap. Redis serializes
the transaction, so of two workers racing for the last slot exactly one sees a
count within cap and the other backs out and tries the next key. This never
overshoots, and it avoids EVAL (fakeredis has no Lua without `lupa`, so the
test suite would not be able to exercise the real code path).

FAIL-OPEN
---------
If Redis is unreachable the pool degrades to the old per-process counting
rather than refusing service — a Redis hiccup must never stop all
transcription. During an outage over-subscription is possible again; that is
the deliberate trade (see _redis_client). The failure is sticky for
_REDIS_RETRY_COOLDOWN so a dead Redis is not re-dialled on every acquire.

Keys are read from env as ASSEMBLYAI_KEY_1..10, falling back to the legacy
single ASSEMBLYAI_API_KEY. (Numbered keys are read directly here rather than in
config, matching GroqKeyPool / OllamaKeyPool.)
"""
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from app.config import settings

logger = logging.getLogger(__name__)

# Number of numbered key slots to scan in env.
_MAX_KEY_SLOTS = 10
# How long a key cools off after an auth/limit failure before re-entering rotation.
_DEFAULT_COOLDOWN_SECONDS = 120.0
# How long a lease lives before it is treated as leaked and purged. Must exceed
# the longest legitimate session (LIVE_MAX_DURATION_SEC) with slack, or a live
# 2h transcription would have its slot reclaimed out from under it.
_LEASE_SLACK_SECONDS = 900  # 15 min
# After a Redis failure, don't re-dial for this long (avoids a per-acquire stall
# against a dead Redis while the in-memory fallback carries the load).
_REDIS_RETRY_COOLDOWN = 30.0

_SESSIONS_KEY = "aai:key:{label}:sessions"
_COOLDOWN_KEY = "aai:key:{label}:cooldown"

# Separates the key label from the unique lease id in the opaque handle
# acquire_key() returns. Callers treat the handle as opaque and hand it back to
# release_key()/report_auth_failure(); only this module parses it.
_LEASE_SEP = "#"


@dataclass
class KeyState:
    """Per-key state. `active_sessions` / cooldown fields are the FALLBACK
    bookkeeping used only while Redis is unreachable; the Redis keys above are
    the source of truth in normal operation."""
    key: str
    label: str  # e.g. "aai_key_1", "aai_key_legacy"
    active_sessions: int = 0
    total_lifetime_sessions: int = 0
    is_cooling: bool = False
    cooldown_until: float = 0.0  # epoch seconds


class AssemblyAIKeyPool:
    """Spreads live sessions across AssemblyAI keys, least-loaded first.

    Thread-safe within a process and consistent ACROSS processes via Redis.
    """

    _instance: Optional["AssemblyAIKeyPool"] = None
    _instance_lock = threading.Lock()

    def __new__(cls) -> "AssemblyAIKeyPool":
        """Singleton — one pool per process (Redis makes the state shared)."""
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
        self._lease_ttl = int(getattr(settings, "LIVE_MAX_DURATION_SEC", 7200)) + _LEASE_SLACK_SECONDS
        self._redis_down_until = 0.0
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

        logger.info(
            f"AssemblyAIKeyPool loaded {len(self._keys)} unique API keys "
            f"(max {self._max_per_key}/key => {self.global_capacity()} concurrent streams, "
            f"{self.safe_capacity()} with one key cooling)"
        )

    # --------------------------------------------------------------------- #
    #  Capacity arithmetic                                                   #
    # --------------------------------------------------------------------- #

    def global_capacity(self) -> int:
        """Absolute ceiling: every key at its per-key cap."""
        return len(self._keys) * self._max_per_key

    def safe_capacity(self) -> int:
        """Ceiling that survives ONE key going into cooldown.

        MAX_LIVE_SESSIONS + MAX_VOICE_SESSIONS should stay at or below this, or
        a single auth/limit failure takes the platform over capacity and the
        remaining keys get overloaded in turn.
        """
        if len(self._keys) <= 1:
            return self.global_capacity()
        return (len(self._keys) - 1) * self._max_per_key

    # --------------------------------------------------------------------- #
    #  Redis plumbing                                                        #
    # --------------------------------------------------------------------- #

    @staticmethod
    def _sessions_key(label: str) -> str:
        return _SESSIONS_KEY.format(label=label)

    @staticmethod
    def _cooldown_key(label: str) -> str:
        return _COOLDOWN_KEY.format(label=label)

    @staticmethod
    def _label_of(lease: str) -> str:
        """Key label out of an opaque lease handle (tolerates a bare label)."""
        return (lease or "").split(_LEASE_SEP, 1)[0]

    def _redis_client(self):
        """Redis client, or None when Redis is known-down (sticky for
        _REDIS_RETRY_COOLDOWN so a dead Redis isn't re-dialled per acquire)."""
        if time.time() < self._redis_down_until:
            return None
        try:
            from app.services.redis_service import get_redis_client
            return get_redis_client()
        except Exception as e:
            self._mark_redis_down(e)
            return None

    def _mark_redis_down(self, exc: Exception) -> None:
        self._redis_down_until = time.time() + _REDIS_RETRY_COOLDOWN
        logger.warning(
            f"[AAIPool] Redis unavailable ({exc}) — falling back to per-process "
            f"counting for {_REDIS_RETRY_COOLDOWN:.0f}s. Concurrency may be "
            f"over-subscribed across workers until it recovers."
        )

    # --------------------------------------------------------------------- #
    #  Public API                                                            #
    # --------------------------------------------------------------------- #

    def acquire_key(self) -> Tuple[str, str]:
        """Reserve the least-loaded key for a new live session.

        Returns:
            (api_key, lease) — `lease` is an OPAQUE handle. Callers must hand it
            back to release_key()/report_auth_failure() and must not parse it.

        Raises:
            RuntimeError: If no keys are configured, or every key is cooling or
            already at its per-key cap.
        """
        if not self._keys:
            raise RuntimeError("No AssemblyAI API keys configured")

        client = self._redis_client()
        if client is None:
            return self._acquire_local()
        try:
            return self._acquire_redis(client)
        except RuntimeError:
            raise  # genuine "at capacity" — not a Redis problem
        except Exception as e:
            self._mark_redis_down(e)
            return self._acquire_local()

    def _acquire_redis(self, client) -> Tuple[str, str]:
        now = time.time()
        lease_id = uuid.uuid4().hex

        # Survey every key in one round-trip: is it cooling, and (after purging
        # expired leases) how loaded is it?
        pipe = client.pipeline()
        for ks in self._keys:
            skey = self._sessions_key(ks.label)
            pipe.exists(self._cooldown_key(ks.label))
            pipe.zremrangebyscore(skey, "-inf", now)
            pipe.zcard(skey)
        raw = pipe.execute()

        candidates = []
        for i, ks in enumerate(self._keys):
            cooling, _purged, count = raw[i * 3], raw[i * 3 + 1], raw[i * 3 + 2]
            if cooling:
                continue
            if count >= self._max_per_key:
                continue
            candidates.append((int(count), ks))

        if not candidates:
            raise RuntimeError(
                "All AssemblyAI API keys are at capacity or cooling. Try again later."
            )

        # Least-loaded first; try the next candidate if we lose a race for the
        # last slot on our first choice.
        candidates.sort(key=lambda pair: pair[0])
        for _count, ks in candidates:
            skey = self._sessions_key(ks.label)
            pipe = client.pipeline()  # transactional: MULTI/EXEC
            pipe.zadd(skey, {lease_id: now + self._lease_ttl})
            pipe.zcard(skey)
            pipe.expire(skey, self._lease_ttl * 2)
            _, after, _ = pipe.execute()
            if int(after) <= self._max_per_key:
                lease = f"{ks.label}{_LEASE_SEP}{lease_id}"
                logger.info(f"[AAIPool] {ks.label} acquired (active={int(after)}/{self._max_per_key})")
                return ks.key, lease
            # Lost the race — undo and fall through to the next candidate.
            client.zrem(skey, lease_id)

        raise RuntimeError(
            "All AssemblyAI API keys are at capacity or cooling. Try again later."
        )

    def _acquire_local(self) -> Tuple[str, str]:
        """Per-process fallback used only while Redis is unreachable."""
        with self._lock:
            now = time.time()
            available = []
            for ks in self._keys:
                if ks.is_cooling and now >= ks.cooldown_until:
                    ks.is_cooling = False
                    logger.info(f"[AAIPool] {ks.label} cooldown expired, back in rotation")
                if not ks.is_cooling and ks.active_sessions < self._max_per_key:
                    available.append(ks)

            if not available:
                raise RuntimeError(
                    "All AssemblyAI API keys are at capacity or cooling. Try again later."
                )

            chosen = min(available, key=lambda k: k.active_sessions)
            chosen.active_sessions += 1
            chosen.total_lifetime_sessions += 1
            logger.info(
                f"[AAIPool] {chosen.label} acquired LOCAL "
                f"(active={chosen.active_sessions}, lifetime={chosen.total_lifetime_sessions})"
            )
            return chosen.key, f"{chosen.label}{_LEASE_SEP}local-{uuid.uuid4().hex}"

    def release_key(self, lease: str) -> None:
        """Release the slot held under `lease`. Idempotent — a double release,
        or a release after the lease already expired, is a no-op."""
        label = self._label_of(lease)
        if not label:
            return

        client = self._redis_client()
        if client is not None:
            try:
                lease_id = (lease or "").split(_LEASE_SEP, 1)[1] if _LEASE_SEP in (lease or "") else ""
                if lease_id:
                    client.zrem(self._sessions_key(label), lease_id)
                    logger.info(f"[AAIPool] {label} released")
                    return
            except Exception as e:
                self._mark_redis_down(e)

        # Fallback bookkeeping (Redis down, or a bare label was passed).
        with self._lock:
            for ks in self._keys:
                if ks.label == label:
                    ks.active_sessions = max(0, ks.active_sessions - 1)
                    logger.info(f"[AAIPool] {ks.label} released LOCAL (active={ks.active_sessions})")
                    break

    def touch_lease(self, lease: str) -> None:
        """Extend a lease so a long-running session is never purged as leaked.

        Optional: leases already outlive LIVE_MAX_DURATION_SEC. Call from an
        existing session heartbeat if you want tighter leak recovery.
        """
        label = self._label_of(lease)
        if not label or _LEASE_SEP not in (lease or ""):
            return
        lease_id = lease.split(_LEASE_SEP, 1)[1]
        client = self._redis_client()
        if client is None:
            return
        try:
            # XX: refresh only an existing member — never resurrect a released one.
            client.zadd(self._sessions_key(label), {lease_id: time.time() + self._lease_ttl}, xx=True)
        except Exception:
            pass  # best-effort

    def report_auth_failure(self, lease: str, cooldown_seconds: float = _DEFAULT_COOLDOWN_SECONDS) -> None:
        """Cool a key off after an auth/limit failure so it drops out of
        rotation FOR EVERY WORKER, not just this one."""
        label = self._label_of(lease)
        if not label:
            return

        client = self._redis_client()
        if client is not None:
            try:
                client.set(self._cooldown_key(label), "1", ex=max(1, int(cooldown_seconds)))
                logger.warning(
                    f"[AAIPool] {label} auth/limit failure — cooling for {cooldown_seconds:.0f}s "
                    f"(all workers)"
                )
                return
            except Exception as e:
                self._mark_redis_down(e)

        with self._lock:
            for ks in self._keys:
                if ks.label == label:
                    ks.is_cooling = True
                    ks.cooldown_until = time.time() + cooldown_seconds
                    logger.warning(
                        f"[AAIPool] {ks.label} auth/limit failure — cooling LOCAL for "
                        f"{cooldown_seconds}s (until "
                        f"{datetime.fromtimestamp(ks.cooldown_until, tz=timezone.utc).isoformat()})"
                    )
                    break

    def key_count(self) -> int:
        """Number of configured keys (for diagnostics)."""
        return len(self._keys)

    def stats(self) -> Dict:
        """Live per-key occupancy, for admin/diagnostics.

        Answers "are the workers actually sharing one count?" without reading
        logs: total_active should track the real number of live sessions across
        the whole deployment, not one worker's share.
        """
        now = time.time()
        out = {
            "key_count": len(self._keys),
            "max_per_key": self._max_per_key,
            "global_capacity": self.global_capacity(),
            "safe_capacity": self.safe_capacity(),
            "backend": "redis",
            "keys": [],
            "total_active": 0,
        }
        client = self._redis_client()
        if client is None:
            out["backend"] = "local-fallback"
            for ks in self._keys:
                out["keys"].append({
                    "label": ks.label,
                    "active": ks.active_sessions,
                    "cooling": ks.is_cooling and now < ks.cooldown_until,
                })
                out["total_active"] += ks.active_sessions
            return out

        try:
            pipe = client.pipeline()
            for ks in self._keys:
                pipe.zremrangebyscore(self._sessions_key(ks.label), "-inf", now)
                pipe.zcard(self._sessions_key(ks.label))
                pipe.exists(self._cooldown_key(ks.label))
            raw = pipe.execute()
            for i, ks in enumerate(self._keys):
                active = int(raw[i * 3 + 1])
                out["keys"].append({
                    "label": ks.label,
                    "active": active,
                    "cooling": bool(raw[i * 3 + 2]),
                })
                out["total_active"] += active
        except Exception as e:
            self._mark_redis_down(e)
            out["backend"] = "local-fallback"
        return out


def get_assemblyai_key_pool() -> AssemblyAIKeyPool:
    """Return the process-wide singleton pool."""
    return AssemblyAIKeyPool()
