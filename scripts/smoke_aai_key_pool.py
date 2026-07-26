#!/usr/bin/env python3
"""Live smoke test: AssemblyAI key pool is genuinely CROSS-PROCESS (2026-07-26).

The unit tests simulate multiple workers with multiple pool *objects* in one
interpreter. This proves the real thing: separate OS processes, a real Redis,
one shared tally — which is exactly what `uvicorn --workers 4` gives us in
production and what the old in-memory counter got wrong.

SAFETY
------
Runs against Redis DB **15**, never the app's DB 0. Production pool state
(`aai:key:*` on DB 0) is never read, written, or flushed — a smoke test that
wiped those would hand live sessions' slots away and over-subscribe the
provider. The script refuses to run if pointed at DB 0.

Fake API key values are used throughout: nothing here talks to AssemblyAI
unless you pass --probe-rate-limit (see below).

USAGE
-----
    python scripts/smoke_aai_key_pool.py
    python scripts/smoke_aai_key_pool.py --redis redis://localhost:6379/15

On the EC2 host, inside the stack:
    docker compose exec api python scripts/smoke_aai_key_pool.py

    --probe-rate-limit          OPT-IN. Opens real streaming sessions against
                                ASSEMBLYAI_KEY_1 in quick succession to find
                                where the provider actually pushes back. This
                                answers "are we on the free 5/min tier or the
                                paid 100+/min tier?". Consumes a little real
                                quota. Off by default.

Exit 0 on PASS, 1 on FAIL.
"""
import argparse
import multiprocessing as mp
import os
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

# Fake keys — positions map to labels aai_key_1..3. Isolated on DB 15.
SMOKE_KEYS = ["smoke-key-a", "smoke-key-b", "smoke-key-c"]
PER_KEY_CAP = 2  # small so the ceiling is easy to hit and assert
EXPECTED_CEILING = len(SMOKE_KEYS) * PER_KEY_CAP  # 6

PASS = "\033[92mPASS\033[0m"
FAIL = "\033[91mFAIL\033[0m"


def _prepare_env(redis_url: str) -> None:
    """Point a (child) process at the smoke Redis with the smoke keys."""
    os.environ["REDIS_URL"] = redis_url
    for i in range(1, 11):
        os.environ.pop(f"ASSEMBLYAI_KEY_{i}", None)
    for i, k in enumerate(SMOKE_KEYS, start=1):
        os.environ[f"ASSEMBLYAI_KEY_{i}"] = k
    os.environ["ASSEMBLYAI_API_KEY"] = ""
    os.environ["ASSEMBLYAI_MAX_CONCURRENT_PER_KEY"] = str(PER_KEY_CAP)


def _fresh_pool():
    """A pool built in THIS process, with settings re-read from env."""
    from app.config import settings
    settings.ASSEMBLYAI_API_KEY = ""
    settings.ASSEMBLYAI_MAX_CONCURRENT_PER_KEY = PER_KEY_CAP
    from app.services.assemblyai_key_pool import AssemblyAIKeyPool
    AssemblyAIKeyPool._instance = None
    return AssemblyAIKeyPool()


# ── Child-process entry points (must be module level for spawn) ───────────

def _child_acquire(redis_url: str, attempts: int, out):
    """Try `attempts` acquires; report how many succeeded."""
    _prepare_env(redis_url)
    pool = _fresh_pool()
    got = 0
    for _ in range(attempts):
        try:
            pool.acquire_key()
            got += 1
        except RuntimeError:
            pass
    out.put(got)


def _child_cool_a_key(redis_url: str, out):
    """Acquire, release, then cool whichever key we were handed."""
    _prepare_env(redis_url)
    pool = _fresh_pool()
    api_key, lease = pool.acquire_key()
    pool.release_key(lease)
    pool.report_auth_failure(lease, cooldown_seconds=600)
    out.put(api_key)


def _child_collect_keys(redis_url: str, attempts: int, out):
    """Report which API keys this process is handed."""
    _prepare_env(redis_url)
    pool = _fresh_pool()
    seen = []
    for _ in range(attempts):
        try:
            seen.append(pool.acquire_key()[0])
        except RuntimeError:
            pass
    out.put(seen)


# ── Harness ──────────────────────────────────────────────────────────────

def _run(ctx, target, *args, timeout=60):
    q = ctx.Queue()
    p = ctx.Process(target=target, args=(*args, q))
    p.start()
    p.join(timeout)
    if p.is_alive():
        p.terminate()
        raise RuntimeError(f"{target.__name__} timed out after {timeout}s")
    return q.get_nowait()


def _reset(client):
    for key in client.scan_iter(match="aai:key:*", count=200):
        client.delete(key)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--redis", default=os.environ.get("SMOKE_REDIS_URL", "redis://localhost:6379/15"))
    ap.add_argument("--probe-rate-limit", action="store_true")
    args = ap.parse_args()

    if args.redis.rstrip("/").endswith("/0") or args.redis.rstrip("/").split("/")[-1].isdigit() is False:
        print(f"{FAIL} refusing to run against '{args.redis}' — use a dedicated DB "
              f"(e.g. .../15) so production pool state is never touched.")
        return 1

    import redis as redis_lib
    try:
        client = redis_lib.from_url(args.redis, socket_connect_timeout=5)
        client.ping()
    except Exception as e:
        print(f"{FAIL} Redis unreachable at {args.redis}: {e}")
        print("      This smoke test REQUIRES a real Redis — that is the whole point.")
        print("      On the EC2 host: docker compose exec api python scripts/smoke_aai_key_pool.py")
        return 1

    print(f"Redis OK: {args.redis}")
    print(f"Config:   {len(SMOKE_KEYS)} keys x cap {PER_KEY_CAP} => ceiling {EXPECTED_CEILING}\n")

    ctx = mp.get_context("spawn")  # never fork: a forked child would inherit
                                   # the parent's already-built singleton and
                                   # the test would prove nothing.
    failures = []

    def check(name, ok, detail=""):
        print(f"  {PASS if ok else FAIL}  {name}" + (f"  — {detail}" if detail else ""))
        if not ok:
            failures.append(name)

    # 1. Global ceiling is shared across processes -------------------------
    print("1. Four separate processes share ONE per-key tally")
    _reset(client)
    totals = [_run(ctx, _child_acquire, args.redis, 5) for _ in range(4)]
    total = sum(totals)
    check(
        "combined acquires == keys x cap (not per-process)",
        total == EXPECTED_CEILING,
        f"processes got {totals}, total {total}, expected {EXPECTED_CEILING}",
    )
    if total == 4 * EXPECTED_CEILING:
        print("      ^ this is the OLD bug: every process had its own counter.")

    # 2. Cooldown crosses processes ---------------------------------------
    print("\n2. A key cooled by one process is cooled for the others")
    _reset(client)
    cooled = _run(ctx, _child_cool_a_key, args.redis)
    seen = _run(ctx, _child_collect_keys, args.redis, 6)
    check(
        "other process never receives the cooled key",
        cooled not in seen,
        f"cooled {cooled!r}, other process saw {sorted(set(seen))}",
    )
    check(
        "remaining keys still serve their full capacity",
        len(seen) == (len(SMOKE_KEYS) - 1) * PER_KEY_CAP,
        f"got {len(seen)}, expected {(len(SMOKE_KEYS) - 1) * PER_KEY_CAP}",
    )

    # 3. Release frees the slot globally -----------------------------------
    print("\n3. A slot released in one process is reusable by another")
    _reset(client)
    _prepare_env(args.redis)
    pool = _fresh_pool()
    leases = []
    for _ in range(EXPECTED_CEILING):
        leases.append(pool.acquire_key()[1])
    before = _run(ctx, _child_acquire, args.redis, 1)
    pool.release_key(leases[0])
    after = _run(ctx, _child_acquire, args.redis, 1)
    check("full pool refuses another process", before == 0)
    check("after release, another process gets the slot", after == 1)

    # 4. Leaked lease self-heals -------------------------------------------
    print("\n4. A crashed worker's lease expires and is reclaimed")
    _reset(client)
    pool = _fresh_pool()
    for _ in range(EXPECTED_CEILING):
        pool.acquire_key()
    blocked = _run(ctx, _child_acquire, args.redis, 1)
    for label in [f"aai_key_{i}" for i in range(1, len(SMOKE_KEYS) + 1)]:
        skey = f"aai:key:{label}:sessions"
        for member in client.zrange(skey, 0, -1):
            client.zadd(skey, {member: time.time() - 1})
    reclaimed = _run(ctx, _child_acquire, args.redis, EXPECTED_CEILING)
    check("full pool blocks before expiry", blocked == 0)
    check("expired leases are purged and reusable", reclaimed == EXPECTED_CEILING,
          f"reclaimed {reclaimed}/{EXPECTED_CEILING}")

    # 5. Backend + capacity arithmetic -------------------------------------
    print("\n5. Reporting")
    _reset(client)
    pool = _fresh_pool()
    stats = pool.stats()
    check("stats() reports the redis backend", stats["backend"] == "redis", stats["backend"])
    check("global_capacity == keys x cap", stats["global_capacity"] == EXPECTED_CEILING)
    check("safe_capacity reserves one key",
          stats["safe_capacity"] == (len(SMOKE_KEYS) - 1) * PER_KEY_CAP)

    # 6. Production caps fit the real key set ------------------------------
    print("\n6. Production caps vs the REAL configured keys")
    os.environ.pop("ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", None)
    for i in range(1, 11):
        os.environ.pop(f"ASSEMBLYAI_KEY_{i}", None)
    real = _real_capacity_report()
    if real:
        print(f"      keys={real['keys']} cap={real['cap']} "
              f"raw={real['raw']} safe={real['safe']}")
        print(f"      MAX_LIVE_SESSIONS + MAX_VOICE_SESSIONS = {real['configured']}")
        check("configured caps <= safe capacity", real["configured"] <= real["safe"])
    else:
        print("      (skipped — no real ASSEMBLYAI_KEY_* in this environment)")

    _reset(client)

    if args.probe_rate_limit:
        _probe_rate_limit()

    print()
    if failures:
        print(f"{FAIL} — {len(failures)} check(s) failed: {', '.join(failures)}")
        return 1
    print(f"{PASS} — all cross-process checks green")
    return 0


def _real_capacity_report():
    """Capacity math for the ACTUAL deployed keys (read fresh from .env)."""
    from dotenv import load_dotenv
    load_dotenv(os.path.join(REPO_ROOT, ".env"), override=True)
    keys = [os.getenv(f"ASSEMBLYAI_KEY_{i}", "").strip() for i in range(1, 11)]
    keys = [k for k in keys if k]
    if not keys:
        legacy = os.getenv("ASSEMBLYAI_API_KEY", "").strip()
        keys = [legacy] if legacy else []
    if not keys:
        return None
    cap = int(os.getenv("ASSEMBLYAI_MAX_CONCURRENT_PER_KEY", "5"))
    n = len(set(keys))
    return {
        "keys": n,
        "cap": cap,
        "raw": n * cap,
        "safe": (n - 1) * cap if n > 1 else n * cap,
        "configured": int(os.getenv("MAX_LIVE_SESSIONS", "10")) + int(os.getenv("MAX_VOICE_SESSIONS", "10")),
    }


def _probe_rate_limit():
    """Open real streaming sessions back-to-back to find the provider's actual
    push-back point. AssemblyAI Universal-Streaming limits NEW SESSIONS PER
    MINUTE (free 5/min, paid 100+/min auto-scaling), NOT concurrent streams —
    so this tells us which tier the account is really on."""
    print("\n7. Live rate-limit probe (real AssemblyAI sessions)")
    from dotenv import load_dotenv
    load_dotenv(os.path.join(REPO_ROOT, ".env"), override=True)
    key = os.getenv("ASSEMBLYAI_KEY_1", "").strip() or os.getenv("ASSEMBLYAI_API_KEY", "").strip()
    if not key:
        print("      (skipped — no ASSEMBLYAI_KEY_1)")
        return
    try:
        import asyncio
        from app.services.assemblyai_service import AssemblyAIRealtimeSession
    except Exception as e:
        print(f"      (skipped — cannot import session class: {e})")
        return

    async def _open_n(n):
        opened, errors = 0, []
        sessions = []
        for i in range(n):
            s = AssemblyAIRealtimeSession(
                on_partial=lambda *_: None,
                on_final=lambda *_: None,
                on_error=lambda m: errors.append(m),
                api_key=key,
            )
            ok = await s.connect()
            if ok:
                opened += 1
                sessions.append(s)
            else:
                break
        for s in sessions:
            try:
                await s.terminate()
            except Exception:
                pass
        return opened, errors

    opened, errors = asyncio.run(_open_n(8))
    print(f"      opened {opened}/8 back-to-back sessions on one key")
    if errors:
        print(f"      first error: {errors[0][:160]}")
    if opened >= 8:
        print("      => comfortably past the free tier's 5/min: PAID key, 100+/min auto-scaling.")
        print("      => the per-key CONCURRENCY cap is not the real constraint; see report.")
    elif opened <= 5:
        print("      => consistent with the FREE tier (5 new sessions/minute).")


if __name__ == "__main__":
    sys.exit(main())
